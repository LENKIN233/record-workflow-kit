from __future__ import annotations

import argparse

from ..core import (
    PROGRAMS_PATH,
    PROGRAM_EVIDENCE_FIELDS,
    SOURCES_PATH,
    SOURCE_ID_PATTERN,
    HarnessError,
    admission_monitoring_enabled,
    file_lock,
    format_table,
    load_json,
    load_jsonl,
    now,
    project_config,
    required_text,
    write_json,
)
from ..domain import refresh_status_after_commit
from ..validation import (
    load_admission_catalog_context,
    program_lifecycle_monitoring_errors,
    program_validation_errors,
    source_validation_errors,
)


def parse_exam_subject(raw: str) -> dict[str, str]:
    if "=" not in raw:
        raise HarnessError("--subject 必须使用 项目代码=项目名称")
    code, name = raw.split("=", 1)
    return {
        "code": required_text(code, "subject code"),
        "name": required_text(name, "subject name"),
    }


def parse_field_evidence(raw: str) -> tuple[str, dict[str, str]]:
    if "=" not in raw:
        raise HarnessError(
            "--evidence 必须使用 字段=SRC-ID@来源定位"
        )
    field, raw_reference = raw.split("=", 1)
    field = required_text(field, "evidence field")
    if field not in PROGRAM_EVIDENCE_FIELDS:
        raise HarnessError(
            "--evidence 字段必须是："
            + "、".join(PROGRAM_EVIDENCE_FIELDS)
        )
    if "@" not in raw_reference:
        raise HarnessError(
            "--evidence 必须使用 字段=SRC-ID@来源定位"
        )
    source_id, locator = raw_reference.split("@", 1)
    source_id = required_text(source_id, "evidence source_id")
    if not SOURCE_ID_PATTERN.fullmatch(source_id):
        raise HarnessError(f"evidence source_id 格式无效：{source_id}")
    return field, {
        "source_id": source_id,
        "locator": required_text(locator, "evidence locator"),
    }


def parse_program_evidence(
    raw_values: list[str],
) -> dict[str, list[dict[str, str]]]:
    evidence = {field: [] for field in PROGRAM_EVIDENCE_FIELDS}
    for raw in raw_values:
        field, reference = parse_field_evidence(raw)
        if reference not in evidence[field]:
            evidence[field].append(reference)
    missing = [field for field, entries in evidence.items() if not entries]
    if missing:
        raise HarnessError(
            "--evidence 缺少字段级证据：" + "、".join(missing)
        )
    return evidence


def parse_retirement_evidence(raw: str) -> dict[str, str]:
    if "@" not in raw:
        raise HarnessError(
            "--evidence 必须使用 SRC-ID@来源定位"
        )
    source_id, locator = raw.split("@", 1)
    source_id = required_text(source_id, "evidence source_id")
    if not SOURCE_ID_PATTERN.fullmatch(source_id):
        raise HarnessError(f"evidence source_id 格式无效：{source_id}")
    return {
        "source_id": source_id,
        "locator": required_text(locator, "evidence locator"),
    }


def referenced_source_ids(program: dict[str, object]) -> list[str]:
    field_evidence = program.get("field_evidence")
    if not isinstance(field_evidence, dict):
        return []
    identifiers: list[str] = []
    for field in PROGRAM_EVIDENCE_FIELDS:
        references = field_evidence.get(field)
        if not isinstance(references, list):
            continue
        for reference in references:
            if not isinstance(reference, dict):
                continue
            source_id = reference.get("source_id")
            if isinstance(source_id, str) and source_id not in identifiers:
                identifiers.append(source_id)
    return identifiers


def build_program_record(
    args: argparse.Namespace,
    timestamp: str,
    *,
    created_at: str | None = None,
) -> dict[str, object]:
    config = project_config()
    target_year = int(config["exam_cycle"]["admission_year"])
    if args.year > target_year:
        raise HarnessError(
            f"--year 不能晚于目标适用年份 {target_year}"
        )
    if args.year == target_year and admission_monitoring_enabled(config):
        raise HarnessError(
            f"{target_year} 目标年度实体只能通过 "
            "program-catalog-apply 从 monitor 批准的正式目录生成"
        )
    if args.year <= 0:
        raise HarnessError("--year 必须为正整数")
    directions = list(
        dict.fromkeys(required_text(item, "direction") for item in args.direction)
    )
    subjects = [parse_exam_subject(item) for item in args.subject]
    subject_names = [subject["name"] for subject in subjects]
    for required_subject in config["required_subjects"]:
        if not any(required_subject in name for name in subject_names):
            raise HarnessError(f"核验项目缺少目标项目：{required_subject}")
    return {
        "code": required_text(args.code, "code"),
        "name": required_text(args.name, "name"),
        "institution": required_text(args.institution, "institution"),
        "research_directions": directions,
        "exam_subjects": subjects,
        "applicable_year": args.year,
        "verification_status": (
            "confirmed_current"
            if args.year == target_year
            else "baseline_previous"
        ),
        "field_evidence": parse_program_evidence(args.evidence),
        "verified_at": timestamp,
        "created_at": created_at or timestamp,
        "withdrawal_reason": None,
        "withdrawn_at": None,
    }


def validated_source_map() -> dict[str, dict[str, object]]:
    sources = load_jsonl(SOURCES_PATH)
    source_errors = source_validation_errors(sources)
    if source_errors:
        raise HarnessError("；".join(source_errors))
    return {
        source["id"]: source
        for source in sources
        if isinstance(source.get("id"), str)
    }


def validate_program_candidate(
    candidate: dict[str, object],
    source_map: dict[str, dict[str, object]],
) -> list[str]:
    if not admission_monitoring_enabled():
        return program_validation_errors(candidate, source_map)
    (
        monitoring,
        approved_source_id,
        approved_catalog,
        context_errors,
    ) = load_admission_catalog_context(source_map, as_of=now().date())
    return [
        *context_errors,
        *program_lifecycle_monitoring_errors(
            candidate,
            monitoring,
            source_map,
        ),
        *program_validation_errors(
            candidate,
            source_map,
            approved_catalog_source_id=approved_source_id,
            approved_catalog=approved_catalog,
            require_catalog_gate=True,
            require_lifecycle_gate=True,
        ),
    ]


def program_index(
    records: list[dict[str, object]],
    code: str,
    year: int,
) -> int:
    indexes = [
        index
        for index, program in enumerate(records)
        if program.get("code") == code
        and program.get("applicable_year") == year
    ]
    if not indexes:
        raise HarnessError(f"找不到实体：{code} / {year}")
    if len(indexes) > 1:
        raise HarnessError(
            f"实体 {code} / {year} 存在重复记录，先运行 check"
        )
    return indexes[0]


def validated_retirement_evidence(
    raw_values: list[str],
    year: int,
    source_map: dict[str, dict[str, object]],
) -> list[dict[str, str]]:
    references: list[dict[str, str]] = []
    for raw in raw_values:
        reference = parse_retirement_evidence(raw)
        if reference not in references:
            references.append(reference)
    for reference in references:
        source_id = reference["source_id"]
        source = source_map.get(source_id)
        if source is None:
            raise HarnessError(f"撤销来源不存在：{source_id}")
        if source.get("status") != "verified":
            raise HarnessError(f"撤销来源尚未 verified：{source_id}")
        if source.get("kind") != "official":
            raise HarnessError(f"撤销来源不是 official：{source_id}")
        if source.get("applicable_year") != year:
            raise HarnessError(f"撤销来源适用年份不一致：{source_id}")
    return references


def command_program_add(args: argparse.Namespace) -> None:
    timestamp = now().isoformat(timespec="seconds")
    record = build_program_record(args, timestamp)
    with file_lock():
        programs = load_json(PROGRAMS_PATH)
        source_map = validated_source_map()
        duplicates = [
            program
            for program in programs.get("programs", [])
            if program.get("code") == record["code"]
            and program.get("applicable_year") == record["applicable_year"]
        ]
        if duplicates:
            raise HarnessError(
                f"实体 {record['code']} / {record['applicable_year']} 已存在"
            )
        candidate = {
            **programs,
            "last_verified_at": timestamp,
            "programs": [*programs.get("programs", []), record],
        }
        errors = validate_program_candidate(candidate, source_map)
        if errors:
            raise HarnessError("；".join(errors))
        write_json(PROGRAMS_PATH, candidate)
        refresh_status_after_commit("专业登记")
    print(
        f"已录入实体 {record['code']} {record['name']} "
        f"（{record['applicable_year']} / {record['verification_status']}）"
    )


def command_program_update(args: argparse.Namespace) -> None:
    timestamp = now().isoformat(timespec="seconds")
    with file_lock():
        programs = load_json(PROGRAMS_PATH)
        records = programs.get("programs", [])
        index = program_index(records, args.code, args.year)
        record = build_program_record(
            args,
            timestamp,
            created_at=records[index].get("created_at"),
        )
        updated_records = list(records)
        updated_records[index] = record
        candidate = {
            **programs,
            "last_verified_at": timestamp,
            "programs": updated_records,
        }
        source_map = validated_source_map()
        errors = validate_program_candidate(candidate, source_map)
        if errors:
            raise HarnessError("；".join(errors))
        write_json(PROGRAMS_PATH, candidate)
        refresh_status_after_commit("专业更新")
    print(
        f"已更新实体 {record['code']} {record['name']} "
        f"（{record['applicable_year']} / {record['verification_status']}）"
    )


def command_program_retire(args: argparse.Namespace) -> None:
    reason = required_text(args.reason, "reason")
    timestamp = now().isoformat(timespec="seconds")
    with file_lock():
        programs = load_json(PROGRAMS_PATH)
        records = programs.get("programs", [])
        index = program_index(records, args.code, args.year)
        existing = records[index]
        if existing.get("verification_status") == "withdrawn":
            raise HarnessError(f"实体 {args.code} / {args.year} 已是 withdrawn")
        source_map = validated_source_map()
        if (
            args.year
            == int(project_config()["exam_cycle"]["admission_year"])
            and admission_monitoring_enabled()
        ):
            raise HarnessError(
                "目标年度撤销必须与其余目录字段同事务更新；请使用 "
                f"program-catalog-apply --retire {args.code}=撤销原因"
            )
        retirement_evidence = validated_retirement_evidence(
            args.evidence,
            args.year,
            source_map,
        )
        existing_field_evidence = existing.get("field_evidence")
        if not isinstance(existing_field_evidence, dict):
            raise HarnessError(
                f"实体 {args.code} / {args.year} field_evidence 损坏，先运行 check"
            )
        retired = {
            **existing,
            "verification_status": "withdrawn",
            "field_evidence": {
                **existing_field_evidence,
                "verification_status": retirement_evidence,
            },
            "verified_at": timestamp,
            "withdrawal_reason": reason,
            "withdrawn_at": timestamp,
        }
        updated_records = list(records)
        updated_records[index] = retired
        candidate = {
            **programs,
            "last_verified_at": timestamp,
            "programs": updated_records,
        }
        errors = validate_program_candidate(candidate, source_map)
        if errors:
            raise HarnessError("；".join(errors))
        write_json(PROGRAMS_PATH, candidate)
        refresh_status_after_commit("专业撤销")
    print(
        f"已撤销实体 {retired['code']} {retired['name']} "
        f"（{retired['applicable_year']}）：{reason}"
    )


def command_program_list(args: argparse.Namespace) -> None:
    programs = load_json(PROGRAMS_PATH).get("programs", [])
    if args.year is not None:
        programs = [
            program
            for program in programs
            if program.get("applicable_year") == args.year
        ]
    rows = [
        [
            program.get("applicable_year", "-"),
            program.get("verification_status", "-"),
            program.get("code", "-"),
            program.get("name", "-"),
            program.get("institution", "-"),
            "、".join(program.get("research_directions", [])),
        ]
        for program in programs
    ]
    if rows:
        print(
            format_table(
                ["适用年", "状态", "代码", "实体", "培养单位", "方向"],
                rows,
            )
        )
    else:
        print("没有符合条件的实体。")


def command_program_show(args: argparse.Namespace) -> None:
    programs = load_json(PROGRAMS_PATH).get("programs", [])
    matches = [
        program
        for program in programs
        if program.get("code") == args.code
        and (
            args.year is None
            or program.get("applicable_year") == args.year
        )
    ]
    if not matches:
        raise HarnessError(f"找不到实体：{args.code}")
    if len(matches) > 1:
        raise HarnessError("该实体存在多个年度，请用 --year 指定")
    program = matches[0]
    print(f"{program['code']} {program['name']}")
    print(f"培养单位：{program['institution']}")
    print(f"适用年份：{program['applicable_year']}")
    print(f"状态：{program['verification_status']}")
    print(f"研究方向：{'、'.join(program['research_directions'])}")
    print(f"来源：{'、'.join(referenced_source_ids(program))}")
    print(f"核验时间：{program['verified_at']}")
    if program.get("verification_status") == "withdrawn":
        print(f"撤销时间：{program['withdrawn_at']}")
        print(f"撤销原因：{program['withdrawal_reason']}")
    print()
    print("完整阶段一项目")
    print(
        format_table(
            ["代码", "名称"],
            [
                [subject["code"], subject["name"]]
                for subject in program["exam_subjects"]
            ],
        )
    )
    print()
    print("字段级证据")
    evidence_rows = [
        [
            field,
            reference["source_id"],
            reference["locator"],
        ]
        for field in PROGRAM_EVIDENCE_FIELDS
        for reference in program["field_evidence"][field]
    ]
    print(format_table(["字段", "来源", "定位"], evidence_rows))
