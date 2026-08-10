from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping

from ..core import (
    PROGRAMS_PATH,
    PROGRAM_EVIDENCE_FIELDS,
    PROGRAM_STATUSES,
    SCHEMA_VERSION,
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
        "admission_lifecycle",
    }
)
ADMISSION_LIFECYCLE_FIELD = "admission_lifecycle"
ADMISSION_LIFECYCLE_FIELDS = frozenset(
    {
        "artifact_schema_version",
        "batch_count",
        "last_batch_id",
        "head_digest",
        "batches",
    }
)
LIFECYCLE_BATCH_FIELDS = frozenset(
    {
        "id",
        "action",
        "admission_year",
        "monitor_check_id",
        "catalog_source_id",
        "institution_code",
        "target_program_codes",
        "recorded_at",
        "transitions",
        "projection_digest",
        "previous_digest",
        "digest",
    }
)
LIFECYCLE_TRANSITION_FIELDS = frozenset(
    {
        "program_code",
        "applicable_year",
        "action",
        "from_status",
        "to_status",
        "reason",
        "effective_at",
        "locator",
    }
)
LIFECYCLE_BATCH_ID_PATTERN = re.compile(r"^PSE-(\d{4,12})$")
MONITOR_CHECK_ID_PATTERN = re.compile(r"^ACHK-\d{4,12}$")
PROGRAM_CODE_PATTERN = re.compile(r"^[0-9A-Z]{6}$")
LIFECYCLE_ACTIONS = frozenset({"establish", "retire", "reinstate"})
LIFECYCLE_GENESIS_DIGEST = "0" * 64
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


def admission_lifecycle_batch_digest(batch: Mapping[str, Any]) -> str:
    """Return the canonical hash-chain digest for one lifecycle batch."""

    payload = {
        key: value
        for key, value in batch.items()
        if key != "digest"
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def program_projection_digest(
    programs: list[Any],
    admission_year: int,
) -> str:
    """Bind one admission year's complete projected program records.

    ``confirmed_current`` becomes ``baseline_previous`` when the project rolls
    to a new year.  The digest therefore normalizes both labels to the status
    that was true in the admission year, while binding every other field
    (including evidence and timestamps) byte-for-byte through canonical JSON.
    """

    projection: list[dict[str, Any]] = []
    for program in programs:
        if (
            not isinstance(program, dict)
            or program.get("applicable_year") != admission_year
        ):
            continue
        normalized = dict(program)
        if normalized.get("verification_status") == "baseline_previous":
            normalized["verification_status"] = "confirmed_current"
        projection.append(normalized)
    projection.sort(key=lambda item: str(item.get("code", "")))
    encoded = json.dumps(
        projection,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _admission_lifecycle_validation_errors(
    lifecycle: Any,
    programs: list[Any],
    source_map: dict[str, dict[str, Any]],
    *,
    target_year: int,
    require_projection_coverage: bool,
) -> list[str]:
    """Validate and replay the private append-only program status ledger."""

    errors: list[str] = []
    if not isinstance(lifecycle, dict):
        return ["data/programs.json admission_lifecycle 必须是对象"]
    errors.extend(
        validate_exact_keys(
            lifecycle,
            ADMISSION_LIFECYCLE_FIELDS,
            PROGRAMS_PATH,
            label="admission_lifecycle",
        )
    )
    if lifecycle.get("artifact_schema_version") != 1:
        errors.append("admission_lifecycle artifact_schema_version 必须为 1")
    batches = lifecycle.get("batches")
    if not isinstance(batches, list):
        return [*errors, "admission_lifecycle batches 必须是数组"]
    batch_count = lifecycle.get("batch_count")
    if (
        not isinstance(batch_count, int)
        or isinstance(batch_count, bool)
        or batch_count < 0
        or batch_count != len(batches)
    ):
        errors.append(
            "admission_lifecycle batch_count 必须等于 batches 长度"
        )

    states: dict[tuple[str, int], str] = {}
    latest_transition: dict[tuple[str, int], dict[str, Any]] = {}
    batch_ids: set[str] = set()
    previous_batch_number = 0
    previous_recorded_at = None
    computed_head_digest = LIFECYCLE_GENESIS_DIGEST
    latest_projection_by_year: dict[int, str] = {}
    for batch_index, batch in enumerate(batches, start=1):
        label = f"admission_lifecycle 第 {batch_index} 个批次"
        if not isinstance(batch, dict):
            errors.append(f"{label}必须是对象")
            continue
        errors.extend(
            validate_exact_keys(
                batch,
                LIFECYCLE_BATCH_FIELDS,
                PROGRAMS_PATH,
                label=label,
            )
        )
        if batch.get("previous_digest") != computed_head_digest:
            errors.append(f"{label} previous_digest 与前序批次不一致")
        computed_digest = admission_lifecycle_batch_digest(batch)
        if batch.get("digest") != computed_digest:
            errors.append(f"{label} digest 与批次规范化内容不一致")
        computed_head_digest = computed_digest
        identifier = batch.get("id")
        match = (
            LIFECYCLE_BATCH_ID_PATTERN.fullmatch(identifier)
            if isinstance(identifier, str)
            else None
        )
        if match is None:
            errors.append(f"{label} id 必须是 PSE-0001 形式")
        else:
            batch_number = int(match.group(1))
            if identifier in batch_ids:
                errors.append(f"admission_lifecycle 批次 ID 重复：{identifier}")
            batch_ids.add(identifier)
            if batch_number <= previous_batch_number:
                errors.append("admission_lifecycle 批次必须按数值 ID 递增")
            previous_batch_number = max(previous_batch_number, batch_number)
        if batch.get("action") != "catalog_apply":
            errors.append(f"{label} action 必须为 catalog_apply")
        batch_year = batch.get("admission_year")
        if (
            not isinstance(batch_year, int)
            or isinstance(batch_year, bool)
            or batch_year <= 0
            or batch_year > target_year
        ):
            errors.append(
                f"{label} admission_year 必须为不晚于 "
                f"{target_year} 的正整数"
            )
            batch_year = None
        projection_digest = batch.get("projection_digest")
        if (
            not isinstance(projection_digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", projection_digest) is None
        ):
            errors.append(f"{label} projection_digest 必须是 64 位 SHA-256")
        elif isinstance(batch_year, int):
            latest_projection_by_year[batch_year] = projection_digest
        if (
            not isinstance(batch.get("institution_code"), str)
            or not batch["institution_code"].strip()
        ):
            errors.append(f"{label} institution_code 不能为空")
        target_program_codes = batch.get("target_program_codes")
        if (
            not isinstance(target_program_codes, list)
            or len(target_program_codes) != 8
            or not all(
                isinstance(code, str)
                and PROGRAM_CODE_PATTERN.fullmatch(code) is not None
                for code in target_program_codes
            )
            or len(set(target_program_codes)) != 8
        ):
            errors.append(
                f"{label} target_program_codes 必须恰好包含 8 个唯一代码"
            )
        monitor_check_id = batch.get("monitor_check_id")
        if (
            not isinstance(monitor_check_id, str)
            or MONITOR_CHECK_ID_PATTERN.fullmatch(monitor_check_id) is None
        ):
            errors.append(f"{label} monitor_check_id 格式无效")
        source_id = batch.get("catalog_source_id")
        source = source_map.get(source_id) if isinstance(source_id, str) else None
        source_year = None
        if not isinstance(source, dict):
            errors.append(f"{label} catalog_source_id 不存在")
        else:
            if source.get("kind") != "official":
                errors.append(f"{label} catalog_source_id 必须为 official")
            if source.get("status") not in {"verified", "superseded"}:
                errors.append(f"{label} catalog_source_id 状态不可信")
            source_year = source.get("applicable_year")
            if (
                not isinstance(source_year, int)
                or isinstance(source_year, bool)
                or source_year <= 0
                or source_year > target_year
            ):
                errors.append(
                    f"{label} catalog_source_id 适用年份必须不晚于 {target_year}"
                )
        recorded_at = None
        try:
            recorded_at = parse_datetime(batch.get("recorded_at"), "recorded_at")
        except (HarnessError, TypeError):
            errors.append(f"{label} recorded_at 必须是带时区 ISO 8601 时刻")
        if recorded_at is not None:
            if recorded_at > now():
                errors.append(f"{label} recorded_at 不能晚于当前时间")
            if previous_recorded_at is not None and recorded_at < previous_recorded_at:
                errors.append("admission_lifecycle 批次 recorded_at 必须单调不减")
            previous_recorded_at = recorded_at

        transitions = batch.get("transitions")
        if not isinstance(transitions, list):
            errors.append(f"{label} transitions 必须是数组")
            continue
        transition_codes: set[str] = set()
        transition_years: set[int] = set()
        for transition_index, transition in enumerate(transitions, start=1):
            transition_label = f"{label}第 {transition_index} 个转换"
            if not isinstance(transition, dict):
                errors.append(f"{transition_label}必须是对象")
                continue
            errors.extend(
                validate_exact_keys(
                    transition,
                    LIFECYCLE_TRANSITION_FIELDS,
                    PROGRAMS_PATH,
                    label=transition_label,
                )
            )
            code = transition.get("program_code")
            year = transition.get("applicable_year")
            if not isinstance(code, str) or not code.strip():
                errors.append(f"{transition_label} program_code 不能为空")
                continue
            if code in transition_codes:
                errors.append(f"{label} 对专业 {code} 含重复转换")
            transition_codes.add(code)
            if (
                not isinstance(year, int)
                or isinstance(year, bool)
                or year <= 0
                or year > target_year
            ):
                errors.append(
                    f"{transition_label} applicable_year 必须不晚于 {target_year}"
                )
                continue
            transition_years.add(year)
            if isinstance(batch_year, int) and year != batch_year:
                errors.append(
                    f"{transition_label} applicable_year 必须等于批次"
                    " admission_year"
                )
            key = (code, year)
            action = transition.get("action")
            if action not in LIFECYCLE_ACTIONS:
                errors.append(f"{transition_label} action 无效")
                continue
            expected = {
                "establish": (None, "confirmed_current"),
                "retire": ("confirmed_current", "withdrawn"),
                "reinstate": ("withdrawn", "confirmed_current"),
            }[action]
            if (
                transition.get("from_status"),
                transition.get("to_status"),
            ) != expected:
                errors.append(f"{transition_label} 状态转换与 action 不一致")
            if states.get(key) != expected[0]:
                errors.append(
                    f"{transition_label} from_status 与事件重放状态不一致"
                )
            reason = transition.get("reason")
            if action == "retire":
                if not isinstance(reason, str) or not reason.strip():
                    errors.append(f"{transition_label} retire 必须记录 reason")
            elif reason is not None:
                errors.append(f"{transition_label} 非 retire 的 reason 必须为 null")
            effective_at = transition.get("effective_at")
            if effective_at != batch.get("recorded_at"):
                errors.append(
                    f"{transition_label} effective_at 必须等于批次 recorded_at"
                )
            if not isinstance(transition.get("locator"), str) or not transition[
                "locator"
            ].strip():
                errors.append(f"{transition_label} locator 不能为空")
            states[key] = expected[1]
            latest_transition[key] = transition
        if len(transition_years) > 1:
            errors.append(f"{label} 不得混合多个招生年度")
        if (
            isinstance(batch_year, int)
            and source_year is not None
            and batch_year != source_year
        ):
            errors.append(f"{label} 批次年度与目录来源适用年份不一致")

    expected_last_batch_id = (
        batches[-1].get("id")
        if batches and isinstance(batches[-1], dict)
        else None
    )
    if lifecycle.get("last_batch_id") != expected_last_batch_id:
        errors.append(
            "admission_lifecycle last_batch_id 必须等于最后一个批次 ID"
        )
    if lifecycle.get("head_digest") != computed_head_digest:
        errors.append(
            "admission_lifecycle head_digest 与批次哈希链不一致"
        )

    program_map = {
        (program.get("code"), program.get("applicable_year")): program
        for program in programs
        if isinstance(program, dict)
        and isinstance(program.get("code"), str)
        and isinstance(program.get("applicable_year"), int)
    }
    for year, expected_digest in latest_projection_by_year.items():
        actual_digest = program_projection_digest(programs, year)
        if actual_digest != expected_digest:
            errors.append(
                f"{year} 年专业投影与 admission_lifecycle "
                "最新批次摘要不一致"
            )
    for key, replayed_status in states.items():
        program = program_map.get(key)
        if not isinstance(program, dict):
            errors.append(
                f"admission_lifecycle 专业 {key[0]}/{key[1]} 缺少当前投影"
            )
            continue
        projected_status = (
            "baseline_previous"
            if key[1] < target_year and replayed_status == "confirmed_current"
            else replayed_status
        )
        if program.get("verification_status") != projected_status:
            errors.append(
                f"专业 {key[0]} 当前状态与 admission_lifecycle 重放结果不一致"
            )
        latest = latest_transition[key]
        if replayed_status == "withdrawn":
            if program.get("withdrawal_reason") != latest.get("reason"):
                errors.append(f"专业 {key[0]} 撤销原因与最后状态事件不一致")
            if program.get("withdrawn_at") != latest.get("effective_at"):
                errors.append(f"专业 {key[0]} 撤销时间与最后状态事件不一致")
        elif (
            program.get("withdrawal_reason") is not None
            or program.get("withdrawn_at") is not None
        ):
            errors.append(f"专业 {key[0]} 恢复后当前撤销字段必须清空")
    for key, program in program_map.items():
        if (
            require_projection_coverage
            and key[1] == target_year
            and key not in states
        ):
            errors.append(
                f"目标年度专业 {key[0]} 缺少 admission_lifecycle 建立事件"
            )
    return errors


def program_validation_errors(
    programs_data: Any,
    source_map: dict[str, dict[str, Any]],
    *,
    approved_catalog_source_id: str | None = None,
    approved_catalog: Mapping[str, Any] | None = None,
    require_catalog_gate: bool = False,
    require_lifecycle_gate: bool = False,
    target_year: int | None = None,
) -> list[str]:
    if not isinstance(programs_data, dict):
        return ["data/programs.json 顶层必须是对象"]
    has_lifecycle = ADMISSION_LIFECYCLE_FIELD in programs_data
    errors = validate_exact_keys(
        programs_data,
        PROGRAMS_DOCUMENT_FIELDS,
        PROGRAMS_PATH,
    )
    if require_lifecycle_gate and not has_lifecycle:
        errors.append("data/programs.json 缺少 admission_lifecycle")
    current_time = now()
    if programs_data.get("schema_version") != SCHEMA_VERSION:
        errors.append(
            f"data/programs.json schema_version 必须为 {SCHEMA_VERSION}"
        )
    programs = programs_data.get("programs")
    if not isinstance(programs, list):
        return [*errors, "data/programs.json 必须包含 programs 数组"]
    if target_year is None:
        target_year = int(project_config()["exam_cycle"]["admission_year"])
    if has_lifecycle:
        errors.extend(
            _admission_lifecycle_validation_errors(
                programs_data.get(ADMISSION_LIFECYCLE_FIELD),
                programs,
                source_map,
                target_year=target_year,
                require_projection_coverage=require_lifecycle_gate,
            )
        )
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
    current_program_codes: set[str] = set()
    catalog_program_map: dict[str, Mapping[str, Any]] = {}
    active_catalog_codes: set[str] = set()
    if require_catalog_gate and approved_catalog_source_id is not None:
        if not isinstance(approved_catalog, Mapping):
            errors.append("目标年度已批准目录缺少可核验的规范化内容")
        else:
            if approved_catalog.get("source_id") != approved_catalog_source_id:
                errors.append("目标年度批准来源与规范化目录 source_id 不一致")
            if approved_catalog.get("year") != target_year:
                errors.append(
                    f"目标年度规范化目录 year 必须为 {target_year}"
                )
            catalog_programs = approved_catalog.get("programs")
            if not isinstance(catalog_programs, list):
                errors.append("目标年度规范化目录缺少 programs 数组")
            else:
                for catalog_program in catalog_programs:
                    if not isinstance(catalog_program, Mapping):
                        errors.append("目标年度规范化目录包含非对象专业")
                        continue
                    catalog_code = catalog_program.get("code")
                    if not isinstance(catalog_code, str) or not catalog_code:
                        errors.append("目标年度规范化目录包含无效专业代码")
                        continue
                    if catalog_code in catalog_program_map:
                        errors.append(
                            f"目标年度规范化目录重复列出专业 {catalog_code}"
                        )
                        continue
                    catalog_program_map[catalog_code] = catalog_program
                    if catalog_program.get("admission_status") == "active":
                        active_catalog_codes.add(catalog_code)
    elif require_catalog_gate and approved_catalog is not None:
        errors.append("目标年度规范化目录存在，但没有 monitor 批准来源")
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
                            and program.get("applicable_year") == target_year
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
        if verification_status == "confirmed_current" and year == target_year:
            if isinstance(program.get("code"), str):
                current_program_codes.add(program["code"])
            if not require_catalog_gate:
                continue
            if approved_catalog_source_id is None:
                errors.append(
                    f"实体 {label} 不能确认：program_catalog monitor 尚未批准"
                    f" {target_year} 正式目录"
                )
                continue
            if isinstance(field_evidence, dict):
                for evidence_field in PROGRAM_EVIDENCE_FIELDS:
                    references = field_evidence.get(evidence_field)
                    approved_is_present = isinstance(references, list) and any(
                        isinstance(reference, dict)
                        and reference.get("source_id")
                        == approved_catalog_source_id
                        for reference in references
                    )
                    if not approved_is_present:
                        errors.append(
                            f"实体 {label} 的 {evidence_field} 证据未包含"
                            f" monitor 批准目录 {approved_catalog_source_id}"
                        )
            catalog_program = catalog_program_map.get(program.get("code"))
            if catalog_program is None:
                errors.append(
                    f"实体 {label} 不在 monitor 批准的目标专业集合中"
                )
                continue
            if catalog_program.get("admission_status") != "active":
                errors.append(
                    f"实体 {label} 在批准目录中不是 active，不能确认为当年在招"
                )
                continue
            if program.get("name") != catalog_program.get("name"):
                errors.append(f"实体 {label} 名称与批准目录不一致")
            catalog_directions = catalog_program.get("directions")
            if not isinstance(catalog_directions, list) or not catalog_directions:
                errors.append(f"实体 {label} 的批准目录方向不可用")
                continue
            expected_directions: list[str] = []
            direction_subjects: list[list[dict[str, str]]] = []
            for catalog_direction in catalog_directions:
                if not isinstance(catalog_direction, Mapping):
                    errors.append(f"实体 {label} 的批准目录方向结构无效")
                    continue
                expected_directions.append(
                    f"{catalog_direction.get('key')} "
                    f"({catalog_direction.get('study_mode')})"
                    f"{catalog_direction.get('name')}"
                )
                raw_subjects = catalog_direction.get("exam_subjects")
                if not isinstance(raw_subjects, list):
                    errors.append(f"实体 {label} 的批准目录科目结构无效")
                    continue
                direction_subjects.append(
                    [
                        {
                            "code": str(subject.get("code")),
                            "name": str(subject.get("name")),
                        }
                        for subject in raw_subjects
                        if isinstance(subject, Mapping)
                    ]
                )
            if program.get("research_directions") != expected_directions:
                errors.append(f"实体 {label} 研究方向与批准目录不一致")
            if direction_subjects:
                expected_subjects = direction_subjects[0]
                if any(
                    subjects_for_direction != expected_subjects
                    for subjects_for_direction in direction_subjects[1:]
                ):
                    errors.append(
                        f"实体 {label} 的批准目录含方向级差异科目，"
                        "当前专业 schema 不能无损表示，拒绝确认"
                    )
                elif program.get("exam_subjects") != expected_subjects:
                    errors.append(f"实体 {label} 考试科目与批准目录不一致")
    if len(identities) != len(set(identities)):
        errors.append("data/programs.json 存在重复的实体代码/适用年份")
    if (
        require_catalog_gate
        and approved_catalog_source_id is not None
        and (
            current_program_codes
            or (
                isinstance(approved_catalog, Mapping)
                and programs_data.get("institution_code")
                == approved_catalog.get("unit_code")
            )
        )
        and current_program_codes != active_catalog_codes
    ):
        missing = sorted(active_catalog_codes - current_program_codes)
        unexpected = sorted(current_program_codes - active_catalog_codes)
        details = []
        if missing:
            details.append("缺少 " + "、".join(missing))
        if unexpected:
            details.append("多出 " + "、".join(unexpected))
        errors.append(
            "目标年度 confirmed_current 集合必须与批准目录 active 集合一致："
            + "；".join(details)
        )
    if (
        require_catalog_gate
        and current_program_codes
        and isinstance(approved_catalog, Mapping)
        and programs_data.get("institution_code")
        != approved_catalog.get("unit_code")
    ):
        errors.append("data/programs.json institution_code 与批准目录单位代码不一致")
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
