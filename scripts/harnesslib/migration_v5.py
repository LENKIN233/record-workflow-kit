from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from .core import (
    HarnessError,
    atomic_write_bytes,
    atomic_write_text,
    file_lock,
)
MIGRATION_NAME = "v4-to-v5"
MANIFEST_VERSION = 4
LEGACY_MANIFEST_VERSIONS = frozenset({2, 3})
TARGET_SCHEMA_VERSION = 5
TARGET_HARNESS_VERSION = "0.6.0"
APPLY_ORDER = (
    "data/learning_records.jsonl",
    "data/syllabus_atoms.jsonl",
    "data/tasks.jsonl",
    "data/programs.json",
    "config/project.json",
)
SOURCE_APPLY_ORDER = (
    "data/learning_records.jsonl",
    "data/syllabus_atoms.jsonl",
    "data/tasks.jsonl",
    "data/admission_monitoring.json",
    "data/programs.json",
    "config/project.json",
)
LEGACY_V2_APPLY_ORDER = (
    "data/learning_records.jsonl",
    "data/tasks.jsonl",
    "data/programs.json",
    "config/project.json",
)
LEGACY_V3_APPLY_ORDER = APPLY_ORDER
MANIFEST_STATUSES = frozenset(
    {"prepared", "applied", "rolled_back", "complete"}
)
PUBLIC_PROJECTION_SOURCE_FIELDS = frozenset(
    {
        "mode",
        "target_sibling",
        "target_project",
        "target_remote",
        "engine_paths",
        "forbidden_terms",
    }
)
PUBLIC_ENGINE_TOP_LEVEL = frozenset(
    {
        ".coveragerc",
        ".gitattributes",
        ".github",
        ".gitignore",
        "Makefile",
        "init.sh",
        "requirements-dev.txt",
        "scripts",
        "tests",
    }
)
SYLLABUS_ATOM_FIELDS = frozenset(
    {
        "id",
        "subject_code",
        "subject_name",
        "module_id",
        "module_name",
        "source_id",
        "official_pages",
        "official_locator",
        "title",
        "primary_unit",
        "reinforcement_units",
    }
)
SYLLABUS_TEXT_FIELDS = (
    "id",
    "subject_code",
    "subject_name",
    "module_id",
    "module_name",
    "source_id",
    "official_locator",
    "title",
)
SOURCE_ID_PATTERN = re.compile(r"^SRC-\d{4,}$")
UNIT_PATTERN = re.compile(r"^U(?:[1-9]|1[0-6])$")


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")


def _jsonl_bytes(records: list[dict[str, Any]]) -> bytes:
    lines = [
        json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        for record in records
    ]
    return ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")


def _load_json_bytes(content: bytes, label: str) -> Any:
    try:
        return json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HarnessError(f"{label} 不是有效 UTF-8 JSON") from exc


def _load_jsonl_bytes(
    content: bytes,
    label: str,
) -> list[dict[str, Any]]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HarnessError(f"{label} 不是有效 UTF-8 JSONL") from exc
    records: list[dict[str, Any]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise HarnessError(
                f"{label} 第 {lineno} 行不是有效 JSON"
            ) from exc
        if not isinstance(record, dict):
            raise HarnessError(f"{label} 第 {lineno} 行必须是对象")
        records.append(record)
    return records


def _nonempty_unique_strings(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(
            isinstance(item, str)
            and item
            and item == item.strip()
            for item in value
        )
        and len(value) == len(set(value))
    )


def _public_projection_errors(projection: dict[str, Any]) -> list[str]:
    mode = projection.get("mode")
    if mode == "fixture":
        return (
            []
            if set(projection) == {"mode"}
            else ["fixture public_projection 只允许 mode 字段"]
        )
    if mode != "source":
        return ["public_projection.mode 必须是 source 或 fixture"]
    errors: list[str] = []
    missing = sorted(PUBLIC_PROJECTION_SOURCE_FIELDS - set(projection))
    unknown = sorted(set(projection) - PUBLIC_PROJECTION_SOURCE_FIELDS)
    if missing:
        errors.append("public_projection 缺少字段：" + ", ".join(missing))
    if unknown:
        errors.append("public_projection 包含未知字段：" + ", ".join(unknown))
    for field in ("target_sibling", "target_project", "target_remote"):
        value = projection.get(field)
        if not (
            isinstance(value, str)
            and value
            and value == value.strip()
            and "\n" not in value
        ):
            errors.append(f"public_projection.{field} 必须是单行非空字符串")
    target_sibling = projection.get("target_sibling")
    if isinstance(target_sibling, str):
        target_parts = Path(target_sibling).parts
        if (
            Path(target_sibling).is_absolute()
            or "\\" in target_sibling
            or len(target_parts) != 2
            or target_parts[0] != ".."
            or target_parts[1] in {"", ".", ".."}
        ):
            errors.append(
                "public_projection.target_sibling 必须是 ../目录名 形式"
            )
    engine_paths = projection.get("engine_paths")
    if not _nonempty_unique_strings(engine_paths):
        errors.append("public_projection.engine_paths 必须是非空不重复数组")
    else:
        for raw_path in engine_paths:
            path = Path(raw_path)
            if (
                path.is_absolute()
                or "\\" in raw_path
                or str(path) != raw_path
                or not path.parts
                or path.parts[0] not in PUBLIC_ENGINE_TOP_LEVEL
                or any(part in {"", ".", "..", ".git"} for part in path.parts)
            ):
                errors.append(
                    "public_projection.engine_paths 含有越界或非 engine 路径："
                    + raw_path
                )
    if not _nonempty_unique_strings(projection.get("forbidden_terms")):
        errors.append("public_projection.forbidden_terms 必须是非空不重复数组")
    return errors


def _syllabus_atom_errors(atoms: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    identifiers: list[str] = []
    for index, atom in enumerate(atoms, start=1):
        label = str(atom.get("id") or f"第 {index} 条")
        missing = sorted(SYLLABUS_ATOM_FIELDS - set(atom))
        unknown = sorted(set(atom) - SYLLABUS_ATOM_FIELDS)
        if missing:
            errors.append(f"考纲 atom {label} 缺少字段：" + ", ".join(missing))
        if unknown:
            errors.append(f"考纲 atom {label} 包含未知字段：" + ", ".join(unknown))
        for field in SYLLABUS_TEXT_FIELDS:
            value = atom.get(field)
            if not (
                isinstance(value, str)
                and value
                and value == value.strip()
            ):
                errors.append(f"考纲 atom {label} {field} 必须是非空字符串")
        identifier = atom.get("id")
        if isinstance(identifier, str) and identifier:
            identifiers.append(identifier)
        source_id = atom.get("source_id")
        if not (
            isinstance(source_id, str)
            and SOURCE_ID_PATTERN.fullmatch(source_id)
        ):
            errors.append(f"考纲 atom {label} source_id 格式无效")
        pages = atom.get("official_pages")
        if not (
            isinstance(pages, list)
            and pages
            and all(
                isinstance(page, int)
                and not isinstance(page, bool)
                and page > 0
                for page in pages
            )
            and pages == sorted(set(pages))
        ):
            errors.append(f"考纲 atom {label} official_pages 必须是升序不重复正整数数组")
        primary = atom.get("primary_unit")
        if not (
            isinstance(primary, str)
            and UNIT_PATTERN.fullmatch(primary)
        ):
            errors.append(f"考纲 atom {label} primary_unit 必须是 U1—U16")
        reinforcement = atom.get("reinforcement_units")
        if not (
            isinstance(reinforcement, list)
            and reinforcement
            and all(
                isinstance(unit, str) and UNIT_PATTERN.fullmatch(unit)
                for unit in reinforcement
            )
            and len(reinforcement) == len(set(reinforcement))
            and primary not in reinforcement
        ):
            errors.append(f"考纲 atom {label} reinforcement_units 格式无效")
    duplicates = sorted(
        identifier
        for identifier in set(identifiers)
        if identifiers.count(identifier) > 1
    )
    if duplicates:
        errors.append("考纲 atom ID 重复：" + ", ".join(duplicates))
    return errors


def _target_config(
    original: bytes,
    *,
    research_categories: list[str] | None,
    public_projection: dict[str, Any] | None,
) -> bytes:
    config = _load_json_bytes(original, "config/project.json")
    if not isinstance(config, dict):
        raise HarnessError("config/project.json 顶层必须是对象")
    if config.get("schema_version") != 4:
        raise HarnessError("v4→v5 迁移要求 config schema_version 为 4")
    if config.get("harness_version") != "0.5.0":
        raise HarnessError("v4→v5 迁移要求 harness_version 为 0.5.0")
    categories = config.get("research_categories", research_categories)
    if not _nonempty_unique_strings(categories):
        raise HarnessError(
            "v4 config 缺少可安全继承的 research_categories；"
            "请显式提供非空、不重复的分类"
        )
    projection = config.get("public_projection", public_projection)
    if not isinstance(projection, dict):
        raise HarnessError(
            "v4 config 缺少 public_projection；"
            "source 仓的目标仓、远端、engine allowlist 和禁词"
            "没有安全默认值，请显式提供完整对象"
        )
    projection_errors = _public_projection_errors(projection)
    if projection_errors:
        raise HarnessError(
            "v5 config 显式输入未通过预检：\n- "
            + "\n- ".join(projection_errors)
        )
    target = {
        **config,
        "schema_version": TARGET_SCHEMA_VERSION,
        "harness_version": TARGET_HARNESS_VERSION,
        "research_categories": categories,
        "public_projection": projection,
    }
    return _json_bytes(target)


def _upgrade_legacy_v5_config(
    original: bytes,
    *,
    research_categories: list[str] | None,
    public_projection: dict[str, Any] | None,
) -> bytes:
    """Complete the contract of an old, already-applied v5 migration."""

    config = _load_json_bytes(original, "config/project.json")
    if not isinstance(config, dict):
        raise HarnessError("config/project.json 顶层必须是对象")
    if config.get("schema_version") != TARGET_SCHEMA_VERSION:
        raise HarnessError("旧迁移恢复要求 config schema_version 为 5")
    categories = config.get("research_categories", research_categories)
    if not _nonempty_unique_strings(categories):
        raise HarnessError(
            "旧版 complete manifest 缺少 research_categories；"
            "请显式提供非空、不重复的分类"
        )
    projection = config.get("public_projection", public_projection)
    if not isinstance(projection, dict):
        raise HarnessError(
            "旧版 complete manifest 缺少 public_projection；"
            "请显式提供完整对象"
        )
    projection_errors = _public_projection_errors(projection)
    if projection_errors:
        raise HarnessError(
            "旧版 v5 config 补全输入未通过预检：\n- "
            + "\n- ".join(projection_errors)
        )
    return _json_bytes(
        {
            **config,
            "harness_version": TARGET_HARNESS_VERSION,
            "research_categories": categories,
            "public_projection": projection,
        }
    )


def _target_syllabus_atoms(content: bytes) -> bytes:
    atoms = _load_jsonl_bytes(content, "data/syllabus_atoms.jsonl")
    if not atoms:
        raise HarnessError("data/syllabus_atoms.jsonl 必须包含至少一条原子")
    errors = _syllabus_atom_errors(atoms)
    if errors:
        raise HarnessError(
            "data/syllabus_atoms.jsonl 未通过迁移预检：\n- "
            + "\n- ".join(errors)
        )
    return _jsonl_bytes(atoms)


def _target_admission_monitoring(
    content: bytes,
    *,
    target_config: bytes,
) -> bytes:
    monitoring = _load_json_bytes(
        content,
        "data/admission_monitoring.json",
    )
    config = _load_json_bytes(target_config, "v5 config/project.json")
    if not isinstance(monitoring, dict):
        raise HarnessError(
            "data/admission_monitoring.json 顶层必须是对象"
        )
    if monitoring.get("artifact_schema_version") != 1:
        raise HarnessError(
            "data/admission_monitoring.json artifact_schema_version 必须为 1"
        )
    target_year = (
        config.get("exam_cycle", {}).get("admission_year")
        if isinstance(config, dict)
        and isinstance(config.get("exam_cycle"), dict)
        else None
    )
    if monitoring.get("target_admission_year") != target_year:
        raise HarnessError(
            "data/admission_monitoring.json target_admission_year "
            "必须与 v5 config 一致"
        )
    if not isinstance(monitoring.get("monitors"), list) or not monitoring[
        "monitors"
    ]:
        raise HarnessError(
            "data/admission_monitoring.json monitors 必须是非空数组"
        )
    if not isinstance(monitoring.get("checks"), list):
        raise HarnessError(
            "data/admission_monitoring.json checks 必须是数组"
        )
    return _json_bytes(monitoring)


def _target_programs(original: bytes) -> bytes:
    programs = _load_json_bytes(original, "data/programs.json")
    if not isinstance(programs, dict):
        raise HarnessError("data/programs.json 顶层必须是对象")
    if programs.get("schema_version") != 4:
        raise HarnessError("v4→v5 迁移要求 programs schema_version 为 4")
    if "admission_lifecycle" in programs:
        raise HarnessError("v4 programs 不应已有 admission_lifecycle")
    return _json_bytes(
        {
            **programs,
            "schema_version": TARGET_SCHEMA_VERSION,
            "admission_lifecycle": {
                "artifact_schema_version": 1,
                "batch_count": 0,
                "last_batch_id": None,
                "head_digest": "0" * 64,
                "batches": [],
            },
        }
    )


def _upgrade_legacy_v5_programs(original: bytes) -> bytes:
    programs = _load_json_bytes(original, "data/programs.json")
    if not isinstance(programs, dict):
        raise HarnessError("data/programs.json 顶层必须是对象")
    if programs.get("schema_version") != TARGET_SCHEMA_VERSION:
        raise HarnessError("旧迁移恢复要求 programs schema_version 为 5")
    lifecycle = programs.get("admission_lifecycle")
    if lifecycle is None:
        lifecycle = {
            "artifact_schema_version": 1,
            "batch_count": 0,
            "last_batch_id": None,
            "head_digest": "0" * 64,
            "batches": [],
        }
    elif not isinstance(lifecycle, dict):
        raise HarnessError("data/programs.json admission_lifecycle 必须是对象")
    return _json_bytes({**programs, "admission_lifecycle": lifecycle})


def _target_tasks(original: bytes) -> bytes:
    tasks = _load_jsonl_bytes(original, "data/tasks.jsonl")
    migrated_tasks: list[dict[str, Any]] = []
    for task_index, task in enumerate(tasks, start=1):
        criteria = task.get("acceptance_criteria")
        if not isinstance(criteria, list) or not criteria:
            raise HarnessError(
                f"data/tasks.jsonl 第 {task_index} 条缺少非空 acceptance_criteria"
            )
        migrated_criteria: list[dict[str, Any]] = []
        for criterion_index, criterion in enumerate(criteria, start=1):
            if not isinstance(criterion, dict):
                raise HarnessError(
                    f"data/tasks.jsonl 第 {task_index} 条第 "
                    f"{criterion_index} 个验收条件必须是对象"
                )
            if "record_evidence" in criterion:
                raise HarnessError(
                    "v4 验收条件不应已有 record_evidence；"
                    "若曾部分迁移，请保留 migration manifest 后续跑"
                )
            if not isinstance(criterion.get("evidence"), list):
                raise HarnessError(
                    f"data/tasks.jsonl 第 {task_index} 条第 "
                    f"{criterion_index} 个验收条件 evidence 必须是数组"
                )
            migrated: dict[str, Any] = {}
            for key, value in criterion.items():
                migrated[key] = value
                if key == "evidence":
                    migrated["record_evidence"] = []
            migrated_criteria.append(migrated)
        migrated_tasks.append(
            {**task, "acceptance_criteria": migrated_criteria}
        )
    return _jsonl_bytes(migrated_tasks)


def _upgrade_legacy_v5_tasks(original: bytes) -> bytes:
    tasks = _load_jsonl_bytes(original, "data/tasks.jsonl")
    migrated_tasks: list[dict[str, Any]] = []
    for task_index, task in enumerate(tasks, start=1):
        criteria = task.get("acceptance_criteria")
        if not isinstance(criteria, list) or not criteria:
            raise HarnessError(
                f"data/tasks.jsonl 第 {task_index} 条缺少非空 acceptance_criteria"
            )
        migrated_criteria: list[dict[str, Any]] = []
        for criterion_index, criterion in enumerate(criteria, start=1):
            if not isinstance(criterion, dict):
                raise HarnessError(
                    f"data/tasks.jsonl 第 {task_index} 条第 "
                    f"{criterion_index} 个验收条件必须是对象"
                )
            record_evidence = criterion.get("record_evidence")
            if record_evidence is not None and not isinstance(
                record_evidence,
                list,
            ):
                raise HarnessError(
                    f"data/tasks.jsonl 第 {task_index} 条第 "
                    f"{criterion_index} 个验收条件 "
                    "record_evidence 必须是数组"
                )
            migrated_criteria.append(
                {
                    **criterion,
                    "record_evidence": (
                        record_evidence
                        if isinstance(record_evidence, list)
                        else []
                    ),
                }
            )
        migrated_tasks.append(
            {**task, "acceptance_criteria": migrated_criteria}
        )
    return _jsonl_bytes(migrated_tasks)


def minimum_v5_validation_errors(root: Path) -> list[str]:
    """Validate only the v5 facts this migration owns.

    The full repository validator is injected by the production entry point
    once the rest of the v5 runtime is available.  Keeping this minimum check
    local lets the migration remain testable during that coordinated change.
    """

    root = root.resolve()
    errors: list[str] = []
    config: Any = None
    source_mode = False
    try:
        config = _load_json_bytes(
            (root / "config/project.json").read_bytes(),
            "config/project.json",
        )
        if not isinstance(config, dict):
            errors.append("config/project.json 顶层必须是对象")
        else:
            if config.get("schema_version") != TARGET_SCHEMA_VERSION:
                errors.append("config/project.json schema_version 必须为 5")
            if config.get("harness_version") != TARGET_HARNESS_VERSION:
                errors.append(
                    "config/project.json harness_version 必须为 0.6.0"
                )
            categories = config.get("research_categories")
            if not _nonempty_unique_strings(categories):
                errors.append(
                    "config/project.json research_categories "
                    "必须是非空、不重复字符串数组"
                )
            projection = config.get("public_projection")
            if not isinstance(projection, dict):
                errors.append(
                    "config/project.json public_projection 必须是对象"
                )
            else:
                errors.extend(_public_projection_errors(projection))
                source_mode = projection.get("mode") == "source"
    except OSError:
        errors.append("缺少文件：config/project.json")
    except HarnessError as exc:
        errors.append(str(exc))

    try:
        programs = _load_json_bytes(
            (root / "data/programs.json").read_bytes(),
            "data/programs.json",
        )
        if not isinstance(programs, dict):
            errors.append("data/programs.json 顶层必须是对象")
        elif programs.get("schema_version") != TARGET_SCHEMA_VERSION:
            errors.append("data/programs.json schema_version 必须为 5")
        else:
            lifecycle = programs.get("admission_lifecycle")
            if not isinstance(lifecycle, dict):
                errors.append(
                    "data/programs.json admission_lifecycle 必须是对象"
                )
            else:
                batches = lifecycle.get("batches")
                if lifecycle.get("artifact_schema_version") != 1:
                    errors.append(
                        "admission_lifecycle artifact_schema_version 必须为 1"
                    )
                if not isinstance(batches, list):
                    errors.append("admission_lifecycle batches 必须是数组")
                elif lifecycle.get("batch_count") != len(batches):
                    errors.append(
                        "admission_lifecycle batch_count 与 batches 不一致"
                    )
                if not isinstance(lifecycle.get("head_digest"), str):
                    errors.append("admission_lifecycle head_digest 必须是字符串")
    except OSError:
        errors.append("缺少文件：data/programs.json")
    except HarnessError as exc:
        errors.append(str(exc))

    try:
        tasks = _load_jsonl_bytes(
            (root / "data/tasks.jsonl").read_bytes(),
            "data/tasks.jsonl",
        )
        for task_index, task in enumerate(tasks, start=1):
            criteria = task.get("acceptance_criteria")
            if not isinstance(criteria, list) or not criteria:
                errors.append(
                    f"data/tasks.jsonl 第 {task_index} 条缺少非空 acceptance_criteria"
                )
                continue
            for criterion_index, criterion in enumerate(criteria, start=1):
                if not isinstance(criterion, dict):
                    errors.append(
                        f"data/tasks.jsonl 第 {task_index} 条第 "
                        f"{criterion_index} 个验收条件必须是对象"
                    )
                    continue
                record_evidence = criterion.get("record_evidence")
                if not isinstance(record_evidence, list) or not all(
                    isinstance(item, str) and item.strip()
                    for item in record_evidence
                ):
                    errors.append(
                        f"data/tasks.jsonl 第 {task_index} 条第 "
                        f"{criterion_index} 个验收条件 "
                        "record_evidence 必须是字符串数组"
                    )
    except OSError:
        errors.append("缺少文件：data/tasks.jsonl")
    except HarnessError as exc:
        errors.append(str(exc))

    try:
        _load_jsonl_bytes(
            (root / "data/learning_records.jsonl").read_bytes(),
            "data/learning_records.jsonl",
        )
    except OSError:
        errors.append("缺少文件：data/learning_records.jsonl")
    except HarnessError as exc:
        errors.append(str(exc))

    try:
        atoms = _load_jsonl_bytes(
            (root / "data/syllabus_atoms.jsonl").read_bytes(),
            "data/syllabus_atoms.jsonl",
        )
        if not atoms:
            errors.append(
                "data/syllabus_atoms.jsonl 必须包含至少一条原子"
            )
        else:
            errors.extend(_syllabus_atom_errors(atoms))
    except OSError:
        errors.append("缺少文件：data/syllabus_atoms.jsonl")
    except HarnessError as exc:
        errors.append(str(exc))

    if source_mode:
        from .validators.admissions import (
            admission_monitoring_validation_errors,
        )

        source_map: dict[str, dict[str, Any]] = {}
        source_identifiers: list[str] = []
        try:
            sources = _load_jsonl_bytes(
                (root / "data/sources.jsonl").read_bytes(),
                "data/sources.jsonl",
            )
            for index, source in enumerate(sources, start=1):
                identifier = source.get("id")
                if not isinstance(identifier, str) or not identifier:
                    errors.append(
                        "data/sources.jsonl "
                        f"第 {index} 条缺少非空字符串 id"
                    )
                    continue
                source_identifiers.append(identifier)
                source_map[identifier] = source
            duplicate_source_ids = sorted(
                identifier
                for identifier in set(source_identifiers)
                if source_identifiers.count(identifier) > 1
            )
            if duplicate_source_ids:
                errors.append(
                    "data/sources.jsonl 来源 ID 重复："
                    + ", ".join(duplicate_source_ids)
                )
        except OSError:
            errors.append("缺少文件：data/sources.jsonl")
        except HarnessError as exc:
            errors.append(str(exc))

        try:
            monitoring = _load_json_bytes(
                (root / "data/admission_monitoring.json").read_bytes(),
                "data/admission_monitoring.json",
            )
        except OSError:
            errors.append("缺少文件：data/admission_monitoring.json")
        except HarnessError as exc:
            errors.append(str(exc))
        else:
            current_time = datetime.now().astimezone()
            errors.extend(
                admission_monitoring_validation_errors(
                    monitoring,
                    source_map,
                    current_date=current_time.date(),
                    current_time=current_time,
                )
            )
            config_year = (
                config.get("exam_cycle", {}).get("admission_year")
                if isinstance(config, dict)
                and isinstance(config.get("exam_cycle"), dict)
                else None
            )
            if (
                isinstance(monitoring, dict)
                and monitoring.get("target_admission_year") != config_year
            ):
                errors.append(
                    "data/admission_monitoring.json target_admission_year "
                    "必须与 config/project.json exam_cycle.admission_year 一致"
                )
    return errors


def _manifest_paths(root: Path) -> tuple[Path, Path]:
    state_directory = root / ".harness-migrations" / MIGRATION_NAME
    return state_directory, state_directory / "manifest.json"


def _write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    atomic_write_text(
        path,
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )


def _valid_digest(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _read_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HarnessError(f"迁移 manifest 无法读取：{path}") from exc
    version = manifest.get("manifest_version") if isinstance(manifest, dict) else None
    files = manifest.get("files") if isinstance(manifest, dict) else None
    file_paths = set(files) if isinstance(files, dict) else set()
    expected_paths: tuple[str, ...] = ()
    if version == 2:
        expected_paths = LEGACY_V2_APPLY_ORDER
    elif version == 3:
        expected_paths = LEGACY_V3_APPLY_ORDER
    elif version == MANIFEST_VERSION:
        if file_paths == set(SOURCE_APPLY_ORDER):
            expected_paths = SOURCE_APPLY_ORDER
        elif file_paths == set(APPLY_ORDER):
            expected_paths = APPLY_ORDER
    if (
        not isinstance(manifest, dict)
        or set(manifest)
        != {"manifest_version", "migration", "status", "files"}
        or not expected_paths
        or manifest.get("migration") != MIGRATION_NAME
        or manifest.get("status") not in MANIFEST_STATUSES
        or not isinstance(manifest.get("files"), dict)
        or set(manifest["files"]) != set(expected_paths)
    ):
        raise HarnessError("迁移 manifest 格式或版本无效")
    for relative_path, entry in manifest["files"].items():
        if (
            not isinstance(entry, dict)
            or set(entry)
            != {
                "original_kind",
                "original_file",
                "original_sha256",
                "target_file",
                "target_sha256",
            }
            or entry.get("original_kind") not in {"absent", "file"}
            or not isinstance(entry.get("target_file"), str)
            or not entry["target_file"]
            or not _valid_digest(entry.get("target_sha256"))
        ):
            raise HarnessError(f"迁移 manifest 条目无效：{relative_path}")
        if entry["original_kind"] == "absent":
            if (
                entry.get("original_file") is not None
                or entry.get("original_sha256") is not None
            ):
                raise HarnessError(
                    f"迁移 manifest absent 条目无效：{relative_path}"
                )
        elif (
            not isinstance(entry.get("original_file"), str)
            or not entry["original_file"]
            or not _valid_digest(entry.get("original_sha256"))
        ):
            raise HarnessError(
                f"迁移 manifest file 条目无效：{relative_path}"
            )
    return manifest


def _manifest_apply_order(manifest: dict[str, Any]) -> tuple[str, ...]:
    version = manifest.get("manifest_version")
    if version == 2:
        return LEGACY_V2_APPLY_ORDER
    if version == 3:
        return LEGACY_V3_APPLY_ORDER
    if version == MANIFEST_VERSION:
        paths = set(manifest.get("files", {}))
        if paths == set(SOURCE_APPLY_ORDER):
            return SOURCE_APPLY_ORDER
        if paths == set(APPLY_ORDER):
            return APPLY_ORDER
    raise HarnessError("迁移 manifest 版本无效")


def _state_content(
    state_directory: Path,
    entry: dict[str, Any],
    key: str,
) -> bytes:
    name = entry.get(key)
    if not isinstance(name, str) or not name:
        raise HarnessError(f"迁移 manifest 缺少 {key}")
    candidate = (state_directory / name).resolve()
    if candidate.parent != state_directory.resolve():
        raise HarnessError(f"迁移状态文件越出状态目录：{name}")
    try:
        return candidate.read_bytes()
    except OSError as exc:
        raise HarnessError(f"迁移状态文件无法读取：{name}") from exc


def prepare_v4_to_v5(
    root: Path,
    *,
    syllabus_atoms_content: bytes | None = None,
    admission_monitoring_content: bytes | None = None,
    research_categories: list[str] | None = None,
    public_projection: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], bool]:
    root = root.resolve()
    state_directory, manifest_path = _manifest_paths(root)
    if manifest_path.exists():
        return _read_manifest(manifest_path), False

    if not minimum_v5_validation_errors(root):
        return {}, False

    config_path = root / "config/project.json"
    if not config_path.is_file():
        raise HarnessError("缺少迁移输入：config/project.json")
    try:
        original_config = config_path.read_bytes()
    except OSError as exc:
        raise HarnessError("无法读取迁移输入：config/project.json") from exc
    target_config = _target_config(
        original_config,
        research_categories=research_categories,
        public_projection=public_projection,
    )
    decoded_target_config = _load_json_bytes(
        target_config,
        "v5 config/project.json",
    )
    source_mode = (
        isinstance(decoded_target_config, dict)
        and isinstance(decoded_target_config.get("public_projection"), dict)
        and decoded_target_config["public_projection"].get("mode") == "source"
    )
    apply_order = SOURCE_APPLY_ORDER if source_mode else APPLY_ORDER

    originals: dict[str, bytes | None] = {}
    for relative_path in apply_order:
        path = root / relative_path
        if path.exists():
            if not path.is_file():
                raise HarnessError(f"迁移输入必须是普通文件：{relative_path}")
            try:
                originals[relative_path] = path.read_bytes()
            except OSError as exc:
                raise HarnessError(f"无法读取迁移输入：{relative_path}") from exc
        else:
            originals[relative_path] = None

    if originals["data/learning_records.jsonl"] is not None:
        raise HarnessError(
            "v4 仓库不应已有 data/learning_records.jsonl；"
            "拒绝覆盖现有文件"
        )
    existing_atoms = originals["data/syllabus_atoms.jsonl"]
    if existing_atoms is not None and syllabus_atoms_content is not None:
        if _target_syllabus_atoms(existing_atoms) != _target_syllabus_atoms(
            syllabus_atoms_content
        ):
            raise HarnessError(
                "data/syllabus_atoms.jsonl 已存在且与显式迁移输入不一致"
            )
    atom_seed = (
        existing_atoms
        if existing_atoms is not None
        else syllabus_atoms_content
    )
    if atom_seed is None:
        raise HarnessError(
            "v4 仓库缺少 data/syllabus_atoms.jsonl；"
            "请用 --syllabus-atoms 提供项目专属的 v5 规范台账"
        )
    monitoring_seed: bytes | None = None
    if source_mode:
        existing_monitoring = originals["data/admission_monitoring.json"]
        if (
            existing_monitoring is not None
            and admission_monitoring_content is not None
            and _target_admission_monitoring(
                existing_monitoring,
                target_config=target_config,
            )
            != _target_admission_monitoring(
                admission_monitoring_content,
                target_config=target_config,
            )
        ):
            raise HarnessError(
                "data/admission_monitoring.json 已存在且与显式迁移输入不一致"
            )
        monitoring_seed = (
            existing_monitoring
            if existing_monitoring is not None
            else admission_monitoring_content
        )
        if monitoring_seed is None:
            raise HarnessError(
                "source-mode v4 仓库缺少 data/admission_monitoring.json；"
                "请用 --admission-monitoring 提供项目专属的 v5 年度监测台账"
            )
    for required in (
        "data/tasks.jsonl",
        "data/programs.json",
        "config/project.json",
    ):
        if originals[required] is None:
            raise HarnessError(f"缺少迁移输入：{required}")

    target_contents: dict[str, bytes] = {
        "data/learning_records.jsonl": b"",
        "data/syllabus_atoms.jsonl": _target_syllabus_atoms(atom_seed),
        "data/tasks.jsonl": _target_tasks(
            originals["data/tasks.jsonl"] or b""
        ),
        "data/programs.json": _target_programs(
            originals["data/programs.json"] or b""
        ),
        "config/project.json": target_config,
    }
    if source_mode and monitoring_seed is not None:
        target_contents["data/admission_monitoring.json"] = (
            _target_admission_monitoring(
                monitoring_seed,
                target_config=target_config,
            )
        )

    state_directory.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict[str, Any]] = {}
    for index, relative_path in enumerate(apply_order, start=1):
        original = originals[relative_path]
        target = target_contents[relative_path]
        original_name = f"{index:02d}.original" if original is not None else None
        target_name = f"{index:02d}.target"
        if original is not None and original_name is not None:
            atomic_write_bytes(state_directory / original_name, original)
        atomic_write_bytes(state_directory / target_name, target)
        files[relative_path] = {
            "original_kind": "file" if original is not None else "absent",
            "original_file": original_name,
            "original_sha256": _digest(original) if original is not None else None,
            "target_file": target_name,
            "target_sha256": _digest(target),
        }
    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "migration": MIGRATION_NAME,
        "status": "prepared",
        "files": files,
    }
    _write_manifest(manifest_path, manifest)
    return manifest, True


def _prepare_completed_legacy_upgrade(
    root: Path,
    legacy_manifest: dict[str, Any],
    *,
    syllabus_atoms_content: bytes | None,
    admission_monitoring_content: bytes | None,
    research_categories: list[str] | None,
    public_projection: dict[str, Any] | None,
) -> dict[str, Any]:
    """Turn an incomplete old ``complete`` marker into a resumable v4 txn.

    The old manifest and its backups remain intact.  The replacement
    transaction uses the already-applied legacy v5 state as its rollback
    point, so a failed contract upgrade never attempts to jump all the way
    back to the original v4 payload.
    """

    version = legacy_manifest.get("manifest_version")
    if version not in LEGACY_MANIFEST_VERSIONS or legacy_manifest.get(
        "status"
    ) != "complete":
        raise HarnessError("只能升级已 complete 的旧版迁移 manifest")

    config_path = root / "config/project.json"
    try:
        original_config = config_path.read_bytes()
    except OSError as exc:
        raise HarnessError("旧迁移恢复缺少 config/project.json") from exc
    target_config = _upgrade_legacy_v5_config(
        original_config,
        research_categories=research_categories,
        public_projection=public_projection,
    )
    decoded_config = _load_json_bytes(target_config, "v5 config/project.json")
    source_mode = (
        isinstance(decoded_config, dict)
        and isinstance(decoded_config.get("public_projection"), dict)
        and decoded_config["public_projection"].get("mode") == "source"
    )
    apply_order = SOURCE_APPLY_ORDER if source_mode else APPLY_ORDER

    originals: dict[str, bytes | None] = {}
    for relative_path in apply_order:
        path = root / relative_path
        if not path.exists():
            originals[relative_path] = None
            continue
        if not path.is_file():
            raise HarnessError(f"旧迁移恢复输入必须是文件：{relative_path}")
        try:
            originals[relative_path] = path.read_bytes()
        except OSError as exc:
            raise HarnessError(
                f"无法读取旧迁移恢复输入：{relative_path}"
            ) from exc

    learning = originals["data/learning_records.jsonl"]
    if learning is None:
        learning = b""
    _load_jsonl_bytes(learning, "data/learning_records.jsonl")

    existing_atoms = originals["data/syllabus_atoms.jsonl"]
    if existing_atoms is not None and syllabus_atoms_content is not None:
        if _target_syllabus_atoms(existing_atoms) != _target_syllabus_atoms(
            syllabus_atoms_content
        ):
            raise HarnessError(
                "旧迁移已有 syllabus atoms 与显式恢复输入不一致"
            )
    atom_seed = existing_atoms or syllabus_atoms_content
    if atom_seed is None:
        raise HarnessError(
            "旧版 complete manifest 缺少 syllabus atoms；"
            "请用 --syllabus-atoms 提供后续跑恢复"
        )

    for required in ("data/tasks.jsonl", "data/programs.json"):
        if originals[required] is None:
            raise HarnessError(f"旧迁移恢复缺少：{required}")

    target_contents: dict[str, bytes] = {
        "data/learning_records.jsonl": learning,
        "data/syllabus_atoms.jsonl": _target_syllabus_atoms(atom_seed),
        "data/tasks.jsonl": _upgrade_legacy_v5_tasks(
            originals["data/tasks.jsonl"] or b""
        ),
        "data/programs.json": _upgrade_legacy_v5_programs(
            originals["data/programs.json"] or b""
        ),
        "config/project.json": target_config,
    }
    if source_mode:
        existing_monitoring = originals["data/admission_monitoring.json"]
        if (
            existing_monitoring is not None
            and admission_monitoring_content is not None
            and _target_admission_monitoring(
                existing_monitoring,
                target_config=target_config,
            )
            != _target_admission_monitoring(
                admission_monitoring_content,
                target_config=target_config,
            )
        ):
            raise HarnessError(
                "旧迁移已有 admission monitoring 与显式恢复输入不一致"
            )
        monitoring_seed = existing_monitoring or admission_monitoring_content
        if monitoring_seed is None:
            raise HarnessError(
                "source-mode 旧版 complete manifest 缺少 admission monitoring；"
                "请用 --admission-monitoring 提供后续跑恢复"
            )
        target_contents["data/admission_monitoring.json"] = (
            _target_admission_monitoring(
                monitoring_seed,
                target_config=target_config,
            )
        )

    state_directory, manifest_path = _manifest_paths(root)
    legacy_bytes = manifest_path.read_bytes()
    legacy_backup = state_directory / f"legacy-v{version}-complete.manifest.json"
    if legacy_backup.exists():
        if legacy_backup.read_bytes() != legacy_bytes:
            raise HarnessError("旧版 complete manifest 备份冲突")
    else:
        atomic_write_bytes(legacy_backup, legacy_bytes)

    files: dict[str, dict[str, Any]] = {}
    for index, relative_path in enumerate(apply_order, start=1):
        original = originals[relative_path]
        target = target_contents[relative_path]
        original_name = (
            f"upgrade-v4-{index:02d}.original"
            if original is not None
            else None
        )
        target_name = f"upgrade-v4-{index:02d}.target"
        if original is not None and original_name is not None:
            atomic_write_bytes(state_directory / original_name, original)
        atomic_write_bytes(state_directory / target_name, target)
        files[relative_path] = {
            "original_kind": "file" if original is not None else "absent",
            "original_file": original_name,
            "original_sha256": (
                _digest(original) if original is not None else None
            ),
            "target_file": target_name,
            "target_sha256": _digest(target),
        }
    upgraded_manifest = {
        "manifest_version": MANIFEST_VERSION,
        "migration": MIGRATION_NAME,
        "status": "prepared",
        "files": files,
    }
    _write_manifest(manifest_path, upgraded_manifest)
    return upgraded_manifest


def _current_state(path: Path) -> tuple[str, bytes | None]:
    if not path.exists():
        return "absent", None
    if not path.is_file():
        raise HarnessError(f"迁移目标必须是普通文件：{path}")
    try:
        return "file", path.read_bytes()
    except OSError as exc:
        raise HarnessError(f"迁移目标无法读取：{path}") from exc


def _classify_current(
    relative_path: str,
    kind: str,
    content: bytes | None,
    entry: dict[str, Any],
) -> str:
    if kind == "file" and content is not None:
        current_digest = _digest(content)
        if current_digest == entry["target_sha256"]:
            return "target"
        if (
            entry["original_kind"] == "file"
            and current_digest == entry["original_sha256"]
        ):
            return "original"
    elif kind == "absent" and entry["original_kind"] == "absent":
        return "original"
    raise HarnessError(
        f"{relative_path} 同时不匹配迁移前或迁移后状态；"
        "为避免覆盖人工修改，迁移已停止"
    )


def _preflight(
    root: Path,
    manifest: dict[str, Any],
) -> tuple[dict[str, str], dict[str, bytes], dict[str, bytes | None]]:
    state_directory, _ = _manifest_paths(root)
    classifications: dict[str, str] = {}
    targets: dict[str, bytes] = {}
    originals: dict[str, bytes | None] = {}
    for relative_path in _manifest_apply_order(manifest):
        entry = manifest["files"][relative_path]
        kind, current = _current_state(root / relative_path)
        classifications[relative_path] = _classify_current(
            relative_path,
            kind,
            current,
            entry,
        )
        target = _state_content(state_directory, entry, "target_file")
        if _digest(target) != entry["target_sha256"]:
            raise HarnessError(f"迁移 target 备份哈希不一致：{relative_path}")
        targets[relative_path] = target
        if entry["original_kind"] == "file":
            original = _state_content(state_directory, entry, "original_file")
            if _digest(original) != entry["original_sha256"]:
                raise HarnessError(
                    f"迁移 original 备份哈希不一致：{relative_path}"
                )
            originals[relative_path] = original
        else:
            originals[relative_path] = None
    return classifications, targets, originals


def apply_prepared_migration(
    root: Path,
    manifest: dict[str, Any],
) -> bool:
    root = root.resolve()
    _, manifest_path = _manifest_paths(root)
    classifications, targets, _ = _preflight(root, manifest)
    changed = False
    for relative_path in _manifest_apply_order(manifest):
        if classifications[relative_path] == "target":
            continue
        atomic_write_bytes(root / relative_path, targets[relative_path])
        changed = True
    manifest["status"] = "applied"
    _write_manifest(manifest_path, manifest)
    return changed


def rollback_prepared_migration(
    root: Path,
    manifest: dict[str, Any],
) -> None:
    root = root.resolve()
    _, manifest_path = _manifest_paths(root)
    classifications, _, originals = _preflight(root, manifest)
    for relative_path in reversed(_manifest_apply_order(manifest)):
        if classifications[relative_path] == "original":
            continue
        path = root / relative_path
        original = originals[relative_path]
        if original is None:
            path.unlink()
        else:
            atomic_write_bytes(path, original)
    manifest["status"] = "rolled_back"
    _write_manifest(manifest_path, manifest)


def mark_migration_complete(root: Path, manifest: dict[str, Any]) -> None:
    _, manifest_path = _manifest_paths(root.resolve())
    manifest["status"] = "complete"
    _write_manifest(manifest_path, manifest)


def _capture_generated_report(root: Path) -> tuple[str, bytes | None]:
    path = root / "docs/generated/status.md"
    if not path.exists():
        return "absent", None
    if not path.is_file():
        raise HarnessError("派生状态报告路径必须是普通文件")
    try:
        return "file", path.read_bytes()
    except OSError as exc:
        raise HarnessError("无法备份派生状态报告") from exc


def _restore_generated_report(
    root: Path,
    backup: tuple[str, bytes | None],
) -> None:
    path = root / "docs/generated/status.md"
    kind, content = backup
    if kind == "absent":
        if path.exists():
            if not path.is_file():
                raise HarnessError("无法恢复派生报告：目标已变为非文件")
            path.unlink()
        return
    if kind != "file" or content is None:
        raise HarnessError("派生报告备份状态无效")
    atomic_write_bytes(path, content)


def run_v4_to_v5(
    root: Path,
    *,
    validate_target: Callable[[], list[str]] | None = None,
    finalize: Callable[[], None] | None = None,
    syllabus_atoms_content: bytes | None = None,
    admission_monitoring_content: bytes | None = None,
    research_categories: list[str] | None = None,
    public_projection: dict[str, Any] | None = None,
) -> str:
    root = root.resolve()
    validator = validate_target or (
        lambda: minimum_v5_validation_errors(root)
    )
    finalizer = finalize or (lambda: None)
    with file_lock(root / ".harness.lock"):
        manifest, prepared_now = prepare_v4_to_v5(
            root,
            syllabus_atoms_content=syllabus_atoms_content,
            admission_monitoring_content=admission_monitoring_content,
            research_categories=research_categories,
            public_projection=public_projection,
        )
        if not manifest:
            errors = validator()
            if errors:
                raise HarnessError(
                    "现有 v5 数据未通过校验：\n- " + "\n- ".join(errors)
                )
            finalizer()
            return "already_v5"
        manifest_version = manifest.get("manifest_version")
        if (
            manifest.get("status") == "complete"
            and manifest_version in LEGACY_MANIFEST_VERSIONS
        ):
            errors = validator()
            if not errors:
                finalizer()
                return "already_complete"
            manifest = _prepare_completed_legacy_upgrade(
                root,
                manifest,
                syllabus_atoms_content=syllabus_atoms_content,
                admission_monitoring_content=admission_monitoring_content,
                research_categories=research_categories,
                public_projection=public_projection,
            )
            prepared_now = False
        elif manifest.get("status") == "complete":
            errors = validator()
            if errors:
                raise HarnessError(
                    "已完成迁移后的当前 v5 数据未通过校验：\n- "
                    + "\n- ".join(errors)
                )
            finalizer()
            return "already_complete"
        if manifest.get("manifest_version") in LEGACY_MANIFEST_VERSIONS:
            legacy_version = manifest.get("manifest_version")
            raise HarnessError(
                f"发现未完成的 v{legacy_version} 迁移 manifest；"
                "新版不会忽略"
                " syllabus/config 完整性种子续跑旧事务。请先用"
                "创建该 manifest 的版本回滚，再使用当前 v4 重新迁移"
            )

        report_backup = _capture_generated_report(root)
        try:
            apply_prepared_migration(root, manifest)
            errors = validator()
            if errors:
                raise HarnessError(
                    "v5 数据未通过迁移后校验：\n- "
                    + "\n- ".join(errors)
                )
            finalizer()
            mark_migration_complete(root, manifest)
        except Exception as exc:
            rollback_errors: list[str] = []
            try:
                rollback_prepared_migration(root, manifest)
            except Exception as rollback_exc:
                rollback_errors.append(f"数据回滚失败：{rollback_exc}")
            try:
                _restore_generated_report(root, report_backup)
            except Exception as report_exc:
                rollback_errors.append(f"派生报告恢复失败：{report_exc}")
            if rollback_errors:
                raise HarnessError(
                    "v5 迁移失败且自动回滚失败；"
                    f"原始错误：{exc}；" + "；".join(rollback_errors)
                ) from exc
            if isinstance(exc, HarnessError):
                raise HarnessError(f"{exc}；已回滚") from exc
            raise HarnessError(
                f"v5 迁移失败：{exc}；已回滚"
            ) from exc
        return "prepared_and_applied" if prepared_now else "resumed"
