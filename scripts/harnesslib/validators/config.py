from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..core import (
    CONFIG_PATH,
    HARNESS_VERSION,
    SCHEMA_VERSION,
    HarnessError,
    normalized_exact_host,
    parse_date,
    today,
)
from .common import validate_exact_keys


PROJECT_CONFIG_FIELDS = frozenset(
    {
        "schema_version",
        "harness_version",
        "project",
        "target_institution_working_name",
        "exam_cycle",
        "required_subjects",
        "research_categories",
        "source_stale_after_days",
        "source_capture_max_bytes",
        "source_capture_timeout_seconds",
        "source_capture_private_host_allowlist",
        "required_official_publishers",
        "official_domain_suffixes",
        "adjacent_material_directories",
        "created_at",
        "timezone",
        "public_projection",
    }
)
EXAM_CYCLE_FIELDS = frozenset(
    {
        "initial_exam_year",
        "admission_year",
    }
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
PUBLIC_PROJECTION_FIXTURE_FIELDS = frozenset({"mode"})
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


def nonempty_string_list(value: Any) -> bool:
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


def positive_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def project_config_validation_errors(config: Any) -> list[str]:
    if not isinstance(config, dict):
        return ["config/project.json 顶层必须是对象"]
    errors = validate_exact_keys(
        config,
        PROJECT_CONFIG_FIELDS,
        CONFIG_PATH,
    )
    if config.get("schema_version") != SCHEMA_VERSION:
        errors.append(
            "config/project.json schema_version "
            f"必须为 {SCHEMA_VERSION}"
        )
    for field in (
        "harness_version",
        "project",
        "target_institution_working_name",
        "timezone",
        "created_at",
    ):
        if (
            not isinstance(config.get(field), str)
            or not config[field].strip()
        ):
            errors.append(f"config/project.json 的 {field} 必须是非空字符串")
    harness_version = config.get("harness_version")
    if harness_version != HARNESS_VERSION:
        errors.append(
            "config/project.json harness_version "
            f"必须与当前代码版本 {HARNESS_VERSION} 一致"
        )
    if isinstance(harness_version, str) and not re.fullmatch(
        r"\d+\.\d+\.\d+",
        harness_version,
    ):
        errors.append("config/project.json harness_version 必须使用 x.y.z 格式")
    created_at = config.get("created_at")
    if isinstance(created_at, str) and created_at:
        try:
            created_date = parse_date(created_at, "created_at")
            if created_date > today():
                errors.append("config/project.json created_at 不能晚于今天")
        except HarnessError as exc:
            errors.append(f"config/project.json {exc}")
    timezone_name = config.get("timezone")
    if isinstance(timezone_name, str) and timezone_name:
        try:
            ZoneInfo(timezone_name)
        except (ZoneInfoNotFoundError, ValueError):
            errors.append("config/project.json timezone 无效")

    cycle = config.get("exam_cycle")
    if not isinstance(cycle, dict):
        errors.append("config/project.json exam_cycle 必须是对象")
    else:
        errors.extend(
            validate_exact_keys(
                cycle,
                EXAM_CYCLE_FIELDS,
                CONFIG_PATH,
                label="config/project.json exam_cycle",
            )
        )
        initial_year = cycle.get("initial_exam_year")
        admission_year = cycle.get("admission_year")
        if not positive_integer(initial_year):
            errors.append("config/project.json initial_exam_year 必须为正整数")
        if not positive_integer(admission_year):
            errors.append("config/project.json admission_year 必须为正整数")
        if (
            positive_integer(initial_year)
            and positive_integer(admission_year)
            and admission_year != initial_year + 1
        ):
            errors.append("适用年份必须是阶段一年份的下一年")

    for field in (
        "required_subjects",
        "required_official_publishers",
        "research_categories",
    ):
        if not nonempty_string_list(config.get(field)):
            errors.append(
                f"config/project.json 的 {field} 必须是非空、不重复字符串数组"
            )
    official_suffixes = config.get("official_domain_suffixes")
    normalized_suffixes = (
        [normalized_exact_host(suffix) for suffix in official_suffixes]
        if isinstance(official_suffixes, list)
        else []
    )
    if (
        not nonempty_string_list(official_suffixes)
        or any(
            suffix is None or "." not in suffix
            for suffix in normalized_suffixes
        )
    ):
        errors.append(
            "config/project.json 的 official_domain_suffixes "
            "必须是非空、不重复的精确域名后缀数组"
        )
    elif len(normalized_suffixes) != len(set(normalized_suffixes)):
        errors.append(
            "config/project.json 的 official_domain_suffixes "
            "经大小写和尾随点归一化后不得重复"
        )
    for field in (
        "source_stale_after_days",
        "source_capture_max_bytes",
        "source_capture_timeout_seconds",
    ):
        if not positive_integer(config.get(field)):
            errors.append(f"config/project.json 的 {field} 必须为正整数")
    private_allowlist = config.get("source_capture_private_host_allowlist")
    normalized_hosts = (
        [normalized_exact_host(host) for host in private_allowlist]
        if isinstance(private_allowlist, list)
        else []
    )
    if not isinstance(private_allowlist, list) or any(
        host is None for host in normalized_hosts
    ):
        errors.append(
            "config/project.json 的 source_capture_private_host_allowlist "
            "必须是精确主机名或 IP 数组，不允许通配符、scheme、端口或路径"
        )
    elif len(normalized_hosts) != len(set(normalized_hosts)):
        errors.append(
            "config/project.json 的 source_capture_private_host_allowlist "
            "经大小写和尾随点归一化后不得重复"
        )
    adjacent = config.get("adjacent_material_directories")
    if not nonempty_string_list(adjacent):
        errors.append(
            "config/project.json 的 adjacent_material_directories "
            "必须是非空、不重复字符串数组"
        )
    elif any(Path(item).is_absolute() for item in adjacent):
        errors.append("adjacent_material_directories 不允许绝对路径")

    projection = config.get("public_projection")
    if not isinstance(projection, dict):
        errors.append("config/project.json 的 public_projection 必须是对象")
    else:
        mode = projection.get("mode")
        if mode == "source":
            errors.extend(
                validate_exact_keys(
                    projection,
                    PUBLIC_PROJECTION_SOURCE_FIELDS,
                    CONFIG_PATH,
                    label="config/project.json public_projection",
                )
            )
            for field in (
                "target_sibling",
                "target_project",
                "target_remote",
            ):
                value = projection.get(field)
                if (
                    not isinstance(value, str)
                    or not value
                    or value != value.strip()
                    or "\n" in value
                ):
                    errors.append(
                        "config/project.json public_projection "
                        f"{field} 必须是单行非空字符串"
                    )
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
                        "public_projection.target_sibling "
                        "必须是 ../目录名 形式的同级相对路径"
                    )
            engine_paths = projection.get("engine_paths")
            if not nonempty_string_list(engine_paths):
                errors.append(
                    "public_projection.engine_paths "
                    "必须是非空、不重复字符串数组"
                )
            else:
                for engine_path in engine_paths:
                    path = Path(engine_path)
                    if (
                        path.is_absolute()
                        or "\\" in engine_path
                        or str(path) != engine_path
                        or any(
                            part in {"", ".", "..", ".git"}
                            for part in path.parts
                        )
                        or not path.parts
                        or path.parts[0] not in PUBLIC_ENGINE_TOP_LEVEL
                    ):
                        errors.append(
                            "public_projection.engine_paths "
                            f"含有越界或非 engine 路径：{engine_path}"
                        )
            if not nonempty_string_list(projection.get("forbidden_terms")):
                errors.append(
                    "public_projection.forbidden_terms "
                    "必须是非空、不重复字符串数组"
                )
        elif mode == "fixture":
            errors.extend(
                validate_exact_keys(
                    projection,
                    PUBLIC_PROJECTION_FIXTURE_FIELDS,
                    CONFIG_PATH,
                    label="config/project.json public_projection",
                )
            )
        else:
            errors.append(
                "public_projection.mode 必须是 source 或 fixture"
            )
    return errors
