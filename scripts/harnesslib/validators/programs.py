from __future__ import annotations

from typing import Any

from ..core import (
    PROGRAMS_PATH,
    PROGRAM_EVIDENCE_FIELDS,
    PROGRAM_STATUSES,
    HarnessError,
    now,
    parse_datetime,
    project_config,
)
from .common import validate_exact_keys


PROGRAMS_DOCUMENT_FIELDS = frozenset(
    {
        "schema_version",
        "admission_year",
        "institution_code",
        "institution_name",
        "last_verified_at",
        "programs",
        "notes",
    }
)
PROGRAM_FIELDS = frozenset(
    {
        "code",
        "name",
        "institution",
        "research_directions",
        "exam_subjects",
        "applicable_year",
        "verification_status",
        "field_evidence",
        "verified_at",
        "created_at",
        "withdrawal_reason",
        "withdrawn_at",
    }
)
SUBJECT_FIELDS = frozenset(
    {
        "code",
        "name",
    }
)
FIELD_EVIDENCE_FIELDS = frozenset(PROGRAM_EVIDENCE_FIELDS)
EVIDENCE_REFERENCE_FIELDS = frozenset(
    {
        "source_id",
        "locator",
    }
)


def program_validation_errors(
    programs_data: Any,
    source_map: dict[str, dict[str, Any]],
) -> list[str]:
    if not isinstance(programs_data, dict):
        return ["data/programs.json 顶层必须是对象"]
    errors = validate_exact_keys(
        programs_data,
        PROGRAMS_DOCUMENT_FIELDS,
        PROGRAMS_PATH,
    )
    current_time = now()
    if programs_data.get("schema_version") != 4:
        errors.append("data/programs.json schema_version 必须为 4")
    programs = programs_data.get("programs")
    if not isinstance(programs, list):
        return [*errors, "data/programs.json 必须包含 programs 数组"]
    target_year = int(project_config()["exam_cycle"]["admission_year"])
    if programs_data.get("admission_year") != target_year:
        errors.append(
            f"data/programs.json admission_year 必须为 {target_year}"
        )
    if not str(programs_data.get("institution_name", "")).strip():
        errors.append("data/programs.json 缺少 institution_name")
    institution_code = programs_data.get("institution_code")
    if institution_code is not None and (
        not isinstance(institution_code, str) or not institution_code.strip()
    ):
        errors.append(
            "data/programs.json institution_code 必须是非空字符串或 null"
        )
    notes = programs_data.get("notes")
    if (
        not isinstance(notes, list)
        or not all(isinstance(note, str) and note.strip() for note in notes)
        or len(notes) != len(set(notes))
    ):
        errors.append(
            "data/programs.json notes 必须是不重复字符串数组"
        )
    required_subjects = project_config().get("required_subjects", [])
    identities: list[tuple[Any, Any]] = []
    verified_values: list[str] = []
    for index, program in enumerate(programs, start=1):
        if not isinstance(program, dict):
            errors.append(f"programs 第 {index} 条必须是对象")
            continue
        label = program.get("code", f"第 {index} 条")
        errors.extend(
            validate_exact_keys(
                program,
                PROGRAM_FIELDS,
                PROGRAMS_PATH,
                label=f"实体 {label}",
            )
        )
        for field in ("code", "name", "institution"):
            if (
                not isinstance(program.get(field), str)
                or not program[field].strip()
            ):
                errors.append(f"实体 {label} 的 {field} 不能为空")
        if isinstance(program.get("code"), str) and isinstance(
            program.get("applicable_year"), int
        ):
            identities.append(
                (program["code"], program["applicable_year"])
            )
        directions = program.get("research_directions")
        if (
            not isinstance(directions, list)
            or not directions
            or not all(
                isinstance(direction, str) and direction.strip()
                for direction in directions
            )
        ):
            errors.append(
                f"实体 {label} research_directions 必须是非空字符串数组"
            )
        elif len(directions) != len(set(directions)):
            errors.append(f"实体 {label} research_directions 存在重复项")
        subjects = program.get("exam_subjects")
        if not isinstance(subjects, list) or not subjects:
            errors.append(f"实体 {label} exam_subjects 必须是非空数组")
        else:
            valid_subjects = []
            for subject_index, subject in enumerate(subjects, start=1):
                if not isinstance(subject, dict):
                    errors.append(
                        f"实体 {label} 第 {subject_index} 个核验项目必须是对象"
                    )
                    continue
                errors.extend(
                    validate_exact_keys(
                        subject,
                        SUBJECT_FIELDS,
                        PROGRAMS_PATH,
                        label=(
                            f"实体 {label} 第 {subject_index} 个核验项目"
                        ),
                    )
                )
                if (
                    not isinstance(subject.get("code"), str)
                    or not subject["code"].strip()
                ):
                    errors.append(
                        f"实体 {label} 第 {subject_index} 个核验项目 code 不能为空"
                    )
                if (
                    not isinstance(subject.get("name"), str)
                    or not subject["name"].strip()
                ):
                    errors.append(
                        f"实体 {label} 第 {subject_index} 个核验项目 name 不能为空"
                    )
                valid_subjects.append(subject)
            subject_codes = [
                str(subject.get("code"))
                for subject in valid_subjects
                if subject.get("code")
            ]
            if len(subject_codes) != len(set(subject_codes)):
                errors.append(f"实体 {label} 的核验项目代码存在重复")
            subject_names = [
                str(subject.get("name", "")) for subject in valid_subjects
            ]
            for required_subject in required_subjects:
                if not any(required_subject in name for name in subject_names):
                    errors.append(
                        f"实体 {label} 未包含目标项目：{required_subject}"
                    )
        verification_status = program.get("verification_status")
        field_evidence = program.get("field_evidence")
        if not isinstance(field_evidence, dict):
            errors.append(f"实体 {label} field_evidence 必须是对象")
        else:
            errors.extend(
                validate_exact_keys(
                    field_evidence,
                    FIELD_EVIDENCE_FIELDS,
                    PROGRAMS_PATH,
                    label=f"实体 {label} field_evidence",
                )
            )
            for evidence_field in sorted(FIELD_EVIDENCE_FIELDS):
                references = field_evidence.get(evidence_field)
                if not isinstance(references, list) or not references:
                    errors.append(
                        f"实体 {label} 的 {evidence_field} "
                        "证据必须是非空数组"
                    )
                    continue
                reference_keys: list[tuple[str, str]] = []
                for evidence_index, reference in enumerate(
                    references,
                    start=1,
                ):
                    evidence_label = (
                        f"实体 {label} 的 {evidence_field} "
                        f"第 {evidence_index} 条证据"
                    )
                    if not isinstance(reference, dict):
                        errors.append(f"{evidence_label}必须是对象")
                        continue
                    errors.extend(
                        validate_exact_keys(
                            reference,
                            EVIDENCE_REFERENCE_FIELDS,
                            PROGRAMS_PATH,
                            label=evidence_label,
                        )
                    )
                    source_id = reference.get("source_id")
                    locator = reference.get("locator")
                    if not isinstance(source_id, str) or not source_id.strip():
                        errors.append(f"{evidence_label} source_id 不能为空")
                        continue
                    if not isinstance(locator, str) or not locator.strip():
                        errors.append(f"{evidence_label} locator 不能为空")
                    else:
                        reference_keys.append((source_id, locator))
                    source = source_map.get(source_id)
                    if source is None:
                        errors.append(
                            f"{evidence_label}引用不存在的来源：{source_id}"
                        )
                        continue
                    allowed_source_statuses = (
                        {"verified"}
                        if verification_status == "confirmed_current"
                        or (
                            verification_status == "withdrawn"
                            and evidence_field == "verification_status"
                        )
                        else {"verified", "superseded"}
                    )
                    if source.get("status") not in allowed_source_statuses:
                        errors.append(
                            f"{evidence_label}引用状态不可信的来源：{source_id}"
                        )
                    if source.get("kind") != "official":
                        errors.append(
                            f"{evidence_label}引用非官方来源：{source_id}"
                        )
                    if source.get("applicable_year") != program.get(
                        "applicable_year"
                    ):
                        errors.append(
                            f"实体 {label} 与来源 {source_id} 的适用年份不一致"
                        )
                if len(reference_keys) != len(set(reference_keys)):
                    errors.append(
                        f"实体 {label} 的 {evidence_field} 证据存在重复项"
                    )
        parsed_created = None
        parsed_verified = None
        parsed_withdrawn = None
        if not program.get("created_at"):
            errors.append(f"实体 {label} 缺少 created_at")
        else:
            try:
                parsed_created = parse_datetime(
                    program["created_at"], "created_at"
                )
            except HarnessError as exc:
                errors.append(f"实体 {label} {exc}")
        if parsed_created and parsed_created > current_time:
            errors.append(f"实体 {label} created_at 不能晚于当前时间")
        if not program.get("verified_at"):
            errors.append(f"实体 {label} 缺少 verified_at")
        else:
            try:
                parsed_verified = parse_datetime(
                    program["verified_at"], "verified_at"
                )
                verified_values.append(program["verified_at"])
            except HarnessError as exc:
                errors.append(f"实体 {label} {exc}")
        if parsed_created and parsed_verified and parsed_verified < parsed_created:
            errors.append(f"实体 {label} verified_at 早于 created_at")
        if parsed_verified and parsed_verified > current_time:
            errors.append(f"实体 {label} verified_at 不能晚于当前时间")
        withdrawal_reason = program.get("withdrawal_reason")
        withdrawn_at = program.get("withdrawn_at")
        if verification_status == "withdrawn":
            if not isinstance(withdrawal_reason, str) or not withdrawal_reason.strip():
                errors.append(f"实体 {label} withdrawn 状态缺少 withdrawal_reason")
            if not withdrawn_at:
                errors.append(f"实体 {label} withdrawn 状态缺少 withdrawn_at")
            else:
                try:
                    parsed_withdrawn = parse_datetime(
                        withdrawn_at,
                        "withdrawn_at",
                    )
                except HarnessError as exc:
                    errors.append(f"实体 {label} {exc}")
            if parsed_withdrawn and parsed_withdrawn > current_time:
                errors.append(f"实体 {label} withdrawn_at 不能晚于当前时间")
            if (
                parsed_created
                and parsed_withdrawn
                and parsed_withdrawn < parsed_created
            ):
                errors.append(f"实体 {label} withdrawn_at 早于 created_at")
            if (
                parsed_verified
                and parsed_withdrawn
                and parsed_withdrawn != parsed_verified
            ):
                errors.append(
                    f"实体 {label} withdrawn_at 必须等于本次 verified_at"
                )
        else:
            if withdrawal_reason is not None:
                errors.append(
                    f"实体 {label} 非 withdrawn 状态不应有 withdrawal_reason"
                )
            if withdrawn_at is not None:
                errors.append(
                    f"实体 {label} 非 withdrawn 状态不应有 withdrawn_at"
                )
        year = program.get("applicable_year")
        if not isinstance(year, int) or isinstance(year, bool) or year <= 0:
            errors.append(f"实体 {label} applicable_year 必须为正整数")
        elif year > target_year:
            errors.append(
                f"实体 {label} applicable_year 不能晚于目标年份 {target_year}"
            )
        expected_status = (
            "confirmed_current"
            if year == target_year
            else "baseline_previous"
        )
        if (
            not isinstance(verification_status, str)
            or verification_status not in PROGRAM_STATUSES
        ):
            errors.append(f"实体 {label} verification_status 无效")
        elif (
            verification_status != "withdrawn"
            and verification_status != expected_status
        ):
            errors.append(
                f"实体 {label} verification_status 应为 {expected_status}"
            )
    if len(identities) != len(set(identities)):
        errors.append("data/programs.json 存在重复的实体代码/适用年份")
    last_verified_at = programs_data.get("last_verified_at")
    if programs:
        if not last_verified_at:
            errors.append("data/programs.json 有实体记录但缺少 last_verified_at")
        else:
            try:
                parse_datetime(last_verified_at, "last_verified_at")
            except HarnessError as exc:
                errors.append(f"data/programs.json {exc}")
            if verified_values and last_verified_at != max(verified_values):
                errors.append(
                    "data/programs.json last_verified_at 不是最新核验时间"
                )
    elif last_verified_at is not None:
        errors.append("data/programs.json 无实体记录时 last_verified_at 必须为 null")
    return errors
