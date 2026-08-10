import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_PATH = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_PATH))

from harnesslib import core
from harnesslib.validation import program_lifecycle_monitoring_errors
from harnesslib.validators import programs as program_validators
from harnesslib.validators.programs import (
    admission_lifecycle_batch_digest,
    program_projection_digest,
    program_validation_errors,
)


TARGET_CODES = (
    "990101",
    "990102",
    "990103",
    "990104",
    "990105",
    "991101",
    "991102",
    "991400",
)
APPROVED_SOURCE_ID = "SRC-9002"
OTHER_OFFICIAL_SOURCE_ID = "SRC-9001"
UNIT_CODE = "80002"


def _timestamp() -> str:
    return core.now().isoformat(timespec="seconds")


def _catalog_subjects(*, variant: bool = False) -> list[dict]:
    return [
        {"sequence": 1, "code": "601", "name": "模块甲"},
        {
            "sequence": 2,
            "code": "603" if variant else "602",
            "name": "模块乙变体" if variant else "模块乙",
        },
    ]


def _direction(
    key: str = "01",
    name: str = "合成方向甲",
    *,
    variant_subjects: bool = False,
) -> dict:
    return {
        "key": key,
        "study_mode": "全日制",
        "name": name,
        "mentor": "合成导师",
        "exam_subjects": _catalog_subjects(variant=variant_subjects),
        "restriction_note": "",
    }


def _active_catalog_program(
    code: str,
    *,
    name: str | None = None,
    directions: list[dict] | None = None,
) -> dict:
    return {
        "code": code,
        "name": name or f"合成专业{code}",
        "admission_status": "active",
        "expected_enrollment": 1,
        "directions": copy.deepcopy(directions or [_direction()]),
    }


def _not_listed_catalog_program(code: str) -> dict:
    return {
        "code": code,
        "name": None,
        "admission_status": "not_listed",
        "expected_enrollment": None,
        "directions": [],
    }


def _catalog(
    *,
    active_codes: tuple[str, ...] = ("990101",),
    directions_by_code: dict[str, list[dict]] | None = None,
) -> dict:
    directions_by_code = directions_by_code or {}
    programs = []
    for code in TARGET_CODES:
        if code in active_codes:
            programs.append(
                _active_catalog_program(
                    code,
                    directions=directions_by_code.get(code),
                )
            )
        else:
            programs.append(_not_listed_catalog_program(code))
    return {
        "schema_version": 1,
        "source_id": APPROVED_SOURCE_ID,
        "year": 2027,
        "unit_code": UNIT_CODE,
        "programs": programs,
    }


def _source_map() -> dict[str, dict]:
    trusted = {
        "status": "verified",
        "kind": "official",
        "applicable_year": 2027,
    }
    return {
        OTHER_OFFICIAL_SOURCE_ID: {
            **trusted,
            "title": "2027 年初试科目公告",
        },
        APPROVED_SOURCE_ID: {
            **trusted,
            "title": "2027 年正式招生专业目录",
        },
    }


def _program_from_catalog(
    catalog_program: dict,
    *,
    evidence_source_id: str = APPROVED_SOURCE_ID,
) -> dict:
    timestamp = _timestamp()
    directions = catalog_program["directions"]
    first_subjects = directions[0]["exam_subjects"]
    return {
        "code": catalog_program["code"],
        "name": catalog_program["name"],
        "institution": core.project_config()[
            "target_institution_working_name"
        ],
        "research_directions": [
            f"{direction['key']} ({direction['study_mode']}){direction['name']}"
            for direction in directions
        ],
        "exam_subjects": [
            {"code": subject["code"], "name": subject["name"]}
            for subject in first_subjects
        ],
        "applicable_year": 2027,
        "verification_status": "confirmed_current",
        "field_evidence": {
            field: [
                {
                    "source_id": evidence_source_id,
                    "locator": f"正式目录中 {catalog_program['code']} 的 {field}",
                }
            ]
            for field in core.PROGRAM_EVIDENCE_FIELDS
        },
        "verified_at": timestamp,
        "created_at": timestamp,
        "withdrawal_reason": None,
        "withdrawn_at": None,
    }


def _programs_document(*programs: dict) -> dict:
    return {
        "schema_version": core.SCHEMA_VERSION,
        "admission_year": 2027,
        "institution_code": UNIT_CODE,
        "institution_name": core.project_config()[
            "target_institution_working_name"
        ],
        "last_verified_at": max(
            (program["verified_at"] for program in programs),
            default=None,
        ),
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


def _document_with_establish_event(program: dict) -> dict:
    document = _programs_document(program)
    timestamp = program["created_at"]
    batch = {
        "id": "PSE-0001",
        "action": "catalog_apply",
        "admission_year": 2027,
        "monitor_check_id": "ACHK-9001",
        "catalog_source_id": APPROVED_SOURCE_ID,
        "institution_code": UNIT_CODE,
        "target_program_codes": list(TARGET_CODES),
        "recorded_at": timestamp,
        "transitions": [
            {
                "program_code": program["code"],
                "applicable_year": 2027,
                "action": "establish",
                "from_status": None,
                "to_status": "confirmed_current",
                "reason": None,
                "effective_at": timestamp,
                "locator": "2027 正式目录首次确认 active",
            }
        ],
        "projection_digest": program_projection_digest(
            document["programs"],
            2027,
        ),
        "previous_digest": "0" * 64,
    }
    batch["digest"] = admission_lifecycle_batch_digest(batch)
    document["admission_lifecycle"] = {
        "artifact_schema_version": 1,
        "batch_count": 1,
        "last_batch_id": "PSE-0001",
        "head_digest": batch["digest"],
        "batches": [batch],
    }
    return document


def _gate_errors(document: dict, catalog: dict | None) -> list[str]:
    return program_validation_errors(
        document,
        _source_map(),
        approved_catalog_source_id=(
            APPROVED_SOURCE_ID if catalog is not None else None
        ),
        approved_catalog=catalog,
        require_catalog_gate=True,
    )


def _monitoring_context(*, check_created_at: str) -> dict:
    return {
        "target_admission_year": 2027,
        "institution_code": UNIT_CODE,
        "target_program_codes": list(TARGET_CODES),
        "catalog_diff_contract": {
            "authoritative_monitor_id": "AMON-0002",
        },
        "checks": [
            {
                "id": "ACHK-9001",
                "monitor_id": "AMON-0002",
                "outcome": "published",
                "material_source_id": APPROVED_SOURCE_ID,
                "created_at": check_created_at,
            }
        ],
    }


class ProgramCatalogGateTests(unittest.TestCase):
    def setUp(self):
        fixture_config = copy.deepcopy(core.project_config())
        fixture_config["target_institution_working_name"] = (
            "fixture organization"
        )
        fixture_config["required_subjects"] = ["模块甲", "模块乙"]
        for target in (core, program_validators):
            patcher = patch.object(
                target,
                "project_config",
                return_value=fixture_config,
            )
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_lifecycle_hash_chain_rejects_each_consistency_change(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)

        valid_errors = program_validation_errors(
            document,
            _source_map(),
            approved_catalog_source_id=APPROVED_SOURCE_ID,
            approved_catalog=catalog,
            require_catalog_gate=True,
            require_lifecycle_gate=True,
        )
        self.assertEqual(valid_errors, [])

        content_changed = copy.deepcopy(document)
        content_changed["admission_lifecycle"]["batches"][0]["transitions"][0][
            "locator"
        ] = "2027 正式目录首次确认 active（已改写）"

        previous_changed = copy.deepcopy(document)
        previous_batch = previous_changed["admission_lifecycle"]["batches"][0]
        previous_batch["previous_digest"] = "1" * 64
        previous_batch["digest"] = admission_lifecycle_batch_digest(
            previous_batch
        )
        previous_changed["admission_lifecycle"]["head_digest"] = previous_batch[
            "digest"
        ]

        head_changed = copy.deepcopy(document)
        head_changed["admission_lifecycle"]["head_digest"] = "f" * 64

        count_changed = copy.deepcopy(document)
        count_changed["admission_lifecycle"]["batch_count"] = 2

        cases = (
            (
                "batch_content",
                content_changed,
                "digest 与批次规范化内容不一致",
            ),
            (
                "previous_digest",
                previous_changed,
                "previous_digest 与前序批次不一致",
            ),
            (
                "head_digest",
                head_changed,
                "head_digest 与批次哈希链不一致",
            ),
            (
                "batch_count",
                count_changed,
                "batch_count 必须等于 batches 长度",
            ),
        )
        for label, mutated, expected_error in cases:
            with self.subTest(change=label):
                errors = program_validation_errors(
                    mutated,
                    _source_map(),
                    approved_catalog_source_id=APPROVED_SOURCE_ID,
                    approved_catalog=catalog,
                    require_catalog_gate=True,
                    require_lifecycle_gate=True,
                )
                self.assertTrue(
                    any(expected_error in error for error in errors),
                    errors,
                )

    def test_lifecycle_recorded_at_respects_monitor_check_boundary(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        boundary = "2026-07-25T12:00:00+08:00"
        batch = document["admission_lifecycle"]["batches"][0]
        batch["recorded_at"] = boundary
        batch["transitions"][0]["effective_at"] = boundary
        batch["digest"] = admission_lifecycle_batch_digest(batch)
        document["admission_lifecycle"]["head_digest"] = batch["digest"]

        at_boundary = program_lifecycle_monitoring_errors(
            document,
            _monitoring_context(check_created_at=boundary),
            _source_map(),
        )
        self.assertEqual(at_boundary, [])

        before_check = program_lifecycle_monitoring_errors(
            document,
            _monitoring_context(
                check_created_at="2026-07-25T12:00:01+08:00"
            ),
            _source_map(),
        )
        self.assertTrue(
            any("不能早于所引 monitor check" in error for error in before_check),
            before_check,
        )

    def test_lifecycle_monitoring_ignores_unsupported_outer_shapes(self):
        monitoring = _monitoring_context(
            check_created_at="2026-07-25T12:00:00+08:00"
        )
        cases = (
            (None, monitoring),
            ({}, None),
            ({}, monitoring),
            ({"admission_lifecycle": []}, monitoring),
            ({"admission_lifecycle": {"batches": {}}}, monitoring),
            (
                {"admission_lifecycle": {"batches": [None, "invalid"]}},
                monitoring,
            ),
        )

        for programs, context in cases:
            with self.subTest(programs=programs, monitoring=context):
                self.assertEqual(
                    program_lifecycle_monitoring_errors(
                        programs,
                        context,
                        _source_map(),
                    ),
                    [],
                )

    def test_lifecycle_monitoring_reports_current_binding_failures(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        batch = document["admission_lifecycle"]["batches"][0]
        batch["institution_code"] = "89999"
        batch["target_program_codes"] = ["990101"]
        batch["recorded_at"] = "invalid timestamp"

        monitoring = _monitoring_context(
            check_created_at="2026-07-25T12:00:00+08:00"
        )
        monitoring["catalog_diff_contract"] = None
        check = monitoring["checks"][0]
        check["monitor_id"] = "AMON-OTHER"
        check["outcome"] = "not_published"
        check["material_source_id"] = OTHER_OFFICIAL_SOURCE_ID
        monitoring["checks"] = [None, {"id": 7}, check]

        errors = program_lifecycle_monitoring_errors(
            document,
            monitoring,
            _source_map(),
        )

        expected_fragments = (
            "单位代码与所属年度 monitor 不一致",
            "目标专业集合与所属年度 monitor 不一致",
            "未绑定 authoritative program_catalog monitor",
            "只能绑定 published 或 unchanged",
            "目录来源与 monitor check 不一致",
        )
        for fragment in expected_fragments:
            self.assertTrue(
                any(fragment in error for error in errors),
                (fragment, errors),
            )

    def test_lifecycle_monitoring_rejects_missing_check_before_time_parse(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        monitoring = _monitoring_context(
            check_created_at="2026-07-25T12:00:00+08:00"
        )
        monitoring["checks"] = [None, {"id": 7}, {"id": "ACHK-OTHER"}]

        errors = program_lifecycle_monitoring_errors(
            document,
            monitoring,
            _source_map(),
        )

        self.assertTrue(
            any("引用不存在的 monitor check" in error for error in errors),
            errors,
        )

    def test_lifecycle_monitoring_ignores_invalid_check_timestamp(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        monitoring = _monitoring_context(check_created_at="invalid timestamp")

        errors = program_lifecycle_monitoring_errors(
            document,
            monitoring,
            _source_map(),
        )

        self.assertEqual(errors, [])

    def test_lifecycle_monitoring_handles_non_snapshot_source_shapes(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        base_document = _document_with_establish_event(program)
        cases = (
            (
                None,
                "2027",
                [None, {"applicable_year": "2027"}],
                {},
            ),
            ("SRC-MISSING", None, None, {}),
            ("SRC-EMPTY", 2027, [], {"SRC-EMPTY": {"snapshot_path": ""}}),
            ("SRC-NONOBJECT", 2027, [], {"SRC-NONOBJECT": "invalid"}),
        )

        for source_id, admission_year, transitions, source_map in cases:
            with self.subTest(source_id=source_id, year=admission_year):
                document = copy.deepcopy(base_document)
                batch = document["admission_lifecycle"]["batches"][0]
                batch["catalog_source_id"] = source_id
                batch["admission_year"] = admission_year
                batch["transitions"] = transitions
                monitoring = _monitoring_context(
                    check_created_at="2026-07-25T12:00:00+08:00"
                )
                monitoring["checks"][0]["outcome"] = "unchanged"
                monitoring["checks"][0]["material_source_id"] = source_id

                errors = program_lifecycle_monitoring_errors(
                    document,
                    monitoring,
                    source_map,
                )

                self.assertEqual(errors, [])

    def test_historical_lifecycle_requires_archive(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        document["admission_lifecycle"]["batches"][0]["admission_year"] = 2026
        archive_path = Mock()
        archive_path.is_file.return_value = False

        with patch(
            "harnesslib.validation.resolve_data_path",
            return_value=archive_path,
        ) as resolve_path:
            errors = program_lifecycle_monitoring_errors(
                document,
                _monitoring_context(
                    check_created_at="2026-07-25T12:00:00+08:00"
                ),
                _source_map(),
            )

        self.assertTrue(any("缺少 2026 年 monitor 归档" in error for error in errors))
        resolve_path.assert_called_once_with(
            "data/admission_monitoring_archive/2026.json"
        )

    def test_historical_lifecycle_reports_archive_read_failure(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        document["admission_lifecycle"]["batches"][0]["admission_year"] = 2026
        archive_path = Mock()
        archive_path.is_file.return_value = True

        with (
            patch(
                "harnesslib.validation.resolve_data_path",
                return_value=archive_path,
            ),
            patch(
                "harnesslib.validation.load_json",
                side_effect=ValueError("fixture archive is unreadable"),
            ),
        ):
            errors = program_lifecycle_monitoring_errors(
                document,
                _monitoring_context(
                    check_created_at="2026-07-25T12:00:00+08:00"
                ),
                _source_map(),
            )

        self.assertTrue(any("历史 monitor 归档无法读取" in error for error in errors))

    def test_historical_lifecycle_rejects_invalid_archive_year_shapes(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        document["admission_lifecycle"]["batches"][0]["admission_year"] = 2026
        archive_path = Mock()
        archive_path.is_file.return_value = True

        for archived in ([], {"target_admission_year": 2025}):
            with self.subTest(archived=archived), patch(
                "harnesslib.validation.resolve_data_path",
                return_value=archive_path,
            ), patch(
                "harnesslib.validation.load_json",
                return_value=archived,
            ):
                errors = program_lifecycle_monitoring_errors(
                    document,
                    _monitoring_context(
                        check_created_at="2026-07-25T12:00:00+08:00"
                    ),
                    _source_map(),
                )

            self.assertTrue(
                any("历史 monitor 归档年度不一致" in error for error in errors),
                errors,
            )

    def test_historical_lifecycle_validates_then_binds_archive(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        batch = document["admission_lifecycle"]["batches"][0]
        batch["admission_year"] = 2026
        batch["transitions"][0]["applicable_year"] = 2026
        batch["recorded_at"] = "2026-07-25T12:00:00+08:00"
        archived = _monitoring_context(
            check_created_at="2026-07-25T12:00:00+08:00"
        )
        archived["target_admission_year"] = 2026
        archived["checks"][0]["outcome"] = "unchanged"
        archive_path = Mock()
        archive_path.is_file.return_value = True
        cases = (
            ("schema", ["fixture schema error"], [], "归档无效"),
            ("fingerprint", [], ["fixture fingerprint error"], "归档无效"),
            ("valid", [], [], None),
        )

        for label, schema_errors, fingerprint_errors, expected in cases:
            with self.subTest(case=label), patch(
                "harnesslib.validation.resolve_data_path",
                return_value=archive_path,
            ), patch(
                "harnesslib.validation.load_json",
                return_value=copy.deepcopy(archived),
            ), patch(
                "harnesslib.validation.admission_monitoring_validation_errors",
                return_value=list(schema_errors),
            ) as validate_archive, patch(
                "harnesslib.validation.monitor_check_fingerprint_errors",
                return_value=list(fingerprint_errors),
            ) as validate_fingerprint:
                errors = program_lifecycle_monitoring_errors(
                    document,
                    _monitoring_context(
                        check_created_at="2026-07-25T12:00:00+08:00"
                    ),
                    _source_map(),
                )

            validate_archive.assert_called_once()
            if schema_errors:
                validate_fingerprint.assert_not_called()
            else:
                validate_fingerprint.assert_called_once()
            if expected is None:
                self.assertEqual(errors, [])
            else:
                self.assertTrue(any(expected in error for error in errors), errors)

    def test_previous_year_establish_replays_as_baseline_after_year_rollover(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        document["admission_year"] = 2028
        document["programs"][0]["verification_status"] = "baseline_previous"
        project_config = copy.deepcopy(core.project_config())
        project_config["exam_cycle"]["admission_year"] = 2028

        with patch(
            "harnesslib.validators.programs.project_config",
            return_value=project_config,
        ):
            errors = program_validation_errors(
                document,
                _source_map(),
                require_catalog_gate=False,
                require_lifecycle_gate=True,
            )

        self.assertEqual(errors, [])

    def test_previous_year_projection_content_is_bound_after_rollover(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)
        document["admission_year"] = 2028
        document["programs"][0]["verification_status"] = "baseline_previous"
        project_config = copy.deepcopy(core.project_config())
        project_config["exam_cycle"]["admission_year"] = 2028

        tampered = copy.deepcopy(document)
        tampered["programs"][0]["name"] = "未经目录事件记录的篡改专业"

        with patch(
            "harnesslib.validators.programs.project_config",
            return_value=project_config,
        ):
            errors = program_validation_errors(
                tampered,
                _source_map(),
                require_catalog_gate=False,
                require_lifecycle_gate=True,
            )

        self.assertTrue(
            any("专业投影" in error and "摘要不一致" in error for error in errors),
            errors,
        )

    def test_lifecycle_extension_is_exact_and_replays_to_projection(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])
        document = _document_with_establish_event(program)

        errors = program_validation_errors(
            document,
            _source_map(),
            approved_catalog_source_id=APPROVED_SOURCE_ID,
            approved_catalog=catalog,
            require_catalog_gate=True,
            require_lifecycle_gate=True,
        )
        self.assertEqual(errors, [])

        broken = copy.deepcopy(document)
        broken["admission_lifecycle"]["batches"][0]["transitions"][0][
            "from_status"
        ] = "withdrawn"
        errors = program_validation_errors(
            broken,
            _source_map(),
            approved_catalog_source_id=APPROVED_SOURCE_ID,
            approved_catalog=catalog,
            require_catalog_gate=True,
            require_lifecycle_gate=True,
        )
        self.assertTrue(any("状态转换" in error for error in errors), errors)

        missing = copy.deepcopy(document)
        del missing["admission_lifecycle"]
        errors = program_validation_errors(
            missing,
            _source_map(),
            approved_catalog_source_id=APPROVED_SOURCE_ID,
            approved_catalog=catalog,
            require_catalog_gate=True,
            require_lifecycle_gate=True,
        )
        self.assertTrue(any("缺少 admission_lifecycle" in error for error in errors))

    def test_other_same_year_official_source_cannot_promote_current_program(self):
        catalog = _catalog()
        program = _program_from_catalog(
            catalog["programs"][0],
            evidence_source_id=OTHER_OFFICIAL_SOURCE_ID,
        )

        errors = _gate_errors(_programs_document(program), catalog)

        for evidence_field in core.PROGRAM_EVIDENCE_FIELDS:
            self.assertTrue(
                any(
                    evidence_field in error
                    and APPROVED_SOURCE_ID in error
                    for error in errors
                ),
                f"{evidence_field} 未被正式目录门禁拦截: {errors}",
            )

    def test_confirmed_current_is_rejected_until_monitor_approves_catalog(self):
        catalog = _catalog()
        program = _program_from_catalog(catalog["programs"][0])

        errors = _gate_errors(_programs_document(program), None)

        self.assertTrue(
            any("monitor 尚未批准" in error for error in errors),
            errors,
        )

    def test_approved_source_id_does_not_allow_fabricated_catalog_fields(self):
        catalog = _catalog()
        canonical = _program_from_catalog(catalog["programs"][0])
        cases = {
            "名称": {"name": "伪造专业名"},
            "研究方向": {"research_directions": ["01 (全日制)伪造方向"]},
            "考试科目": {
                "exam_subjects": [
                    {"code": "601", "name": "模块甲"},
                    {"code": "602", "name": "模块乙伪造版"},
                ]
            },
        }

        for expected, mutation in cases.items():
            with self.subTest(field=expected):
                program = copy.deepcopy(canonical)
                program.update(mutation)
                errors = _gate_errors(_programs_document(program), catalog)
                self.assertTrue(
                    any(
                        expected in error and "批准目录" in error
                        for error in errors
                    ),
                    errors,
                )

    def test_each_field_evidence_category_must_include_approved_catalog(self):
        catalog = _catalog()
        canonical = _program_from_catalog(catalog["programs"][0])

        for evidence_field in core.PROGRAM_EVIDENCE_FIELDS:
            with self.subTest(evidence_field=evidence_field):
                program = copy.deepcopy(canonical)
                program["field_evidence"][evidence_field] = [
                    {
                        "source_id": OTHER_OFFICIAL_SOURCE_ID,
                        "locator": "同年科目公告",
                    }
                ]
                errors = _gate_errors(_programs_document(program), catalog)
                self.assertTrue(
                    any(
                        evidence_field in error
                        and APPROVED_SOURCE_ID in error
                        for error in errors
                    ),
                    errors,
                )

    def test_current_program_set_must_equal_all_active_catalog_programs(self):
        catalog = _catalog(active_codes=("990101", "990102"))
        only_one_current = _program_from_catalog(catalog["programs"][0])

        errors = _gate_errors(
            _programs_document(only_one_current),
            catalog,
        )

        self.assertTrue(
            any(
                "confirmed_current 集合" in error
                and "990102" in error
                for error in errors
            ),
            errors,
        )

    def test_applied_catalog_marker_prevents_deleting_all_current_programs(self):
        catalog = _catalog(active_codes=("990101", "990102"))
        applied_but_emptied = _programs_document()

        errors = _gate_errors(applied_but_emptied, catalog)

        self.assertTrue(
            any(
                "confirmed_current 集合" in error
                and "990101" in error
                and "990102" in error
                for error in errors
            ),
            errors,
        )

    def test_new_approval_can_wait_for_first_atomic_apply(self):
        catalog = _catalog(active_codes=("990101", "990102"))
        not_yet_applied = _programs_document()
        not_yet_applied["institution_code"] = None

        errors = _gate_errors(not_yet_applied, catalog)

        self.assertEqual(errors, [])

    def test_not_listed_catalog_program_cannot_be_confirmed_current(self):
        catalog = _catalog(active_codes=("990102",))
        not_listed = copy.deepcopy(catalog["programs"][0])
        # A current entity still needs representable fields; these values must
        # not make a catalog-level not_listed state promotable.
        not_listed.update(
            {
                "name": "伪造在招专业",
                "directions": [_direction()],
            }
        )
        program = _program_from_catalog(not_listed)

        errors = _gate_errors(_programs_document(program), catalog)

        self.assertTrue(
            any("not_listed" in error or "不是 active" in error for error in errors),
            errors,
        )

    def test_direction_level_subject_difference_fails_closed(self):
        catalog = _catalog(
            directions_by_code={
                "990101": [
                    _direction("01", "方向甲"),
                    _direction("02", "方向乙", variant_subjects=True),
                ]
            }
        )
        program = _program_from_catalog(catalog["programs"][0])

        errors = _gate_errors(_programs_document(program), catalog)

        self.assertTrue(
            any(
                "方向级差异科目" in error and "拒绝确认" in error
                for error in errors
            ),
            errors,
        )

    def test_gate_disabled_preserves_generic_fixture_compatibility(self):
        catalog = _catalog()
        program = _program_from_catalog(
            catalog["programs"][0],
            evidence_source_id=OTHER_OFFICIAL_SOURCE_ID,
        )
        document = _programs_document(program)
        document["institution_code"] = None

        errors = program_validation_errors(
            document,
            _source_map(),
            approved_catalog_source_id=None,
            approved_catalog=None,
            require_catalog_gate=False,
        )

        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
