from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Literal

from .core import (
    PROGRAMS_PATH,
    ROOT,
    SOURCES_PATH,
    STATUS_REPORT_PATH,
    STUDY_LOGS_PATH,
    TASKS_PATH,
    HarnessError,
    allowed_data_roots,
    load_json,
    load_jsonl,
    project_config,
    relative,
    resolve_data_path,
)
from .domain import render_status_report
from .validators.common import validate_required_keys
from .validators.config import project_config_validation_errors
from .validators.programs import program_validation_errors
from .validators.repository import markdown_link_errors, text_quality_errors
from .validators.sources import source_validation_errors
from .validators.study import study_log_validation_errors
from .validators.tasks import task_validation_errors

__all__ = [
    "VALIDATION_PROFILES",
    "collect_validation_errors",
    "external_source_reference_ids",
    "project_config_validation_errors",
    "program_validation_errors",
    "markdown_link_errors",
    "source_validation_errors",
    "study_log_validation_errors",
    "task_validation_errors",
    "text_quality_errors",
    "validate_required_keys",
]

ValidationProfile = Literal["local", "remote"]
VALIDATION_PROFILES: tuple[ValidationProfile, ...] = ("local", "remote")


def external_source_reference_ids(
    sources: list[dict[str, object]],
) -> set[str]:
    """Return source IDs whose local content lives outside the repository."""
    identifiers: set[str] = set()
    repository_root = ROOT.resolve()
    for source in sources:
        raw_path = source.get("local_path")
        identifier = source.get("id")
        if not isinstance(raw_path, str) or not raw_path:
            continue
        if not isinstance(identifier, str) or not identifier:
            continue
        try:
            resolved = resolve_data_path(raw_path)
        except HarnessError:
            continue
        if not resolved.is_relative_to(repository_root):
            identifiers.add(identifier)
    return identifiers


def _remote_source_records(
    sources: list[dict[str, object]],
) -> tuple[list[dict[str, object]], set[str]]:
    """Replace external content paths with unmounted sentinels.

    The source validator can then enforce all metadata and state invariants
    without opening workstation-only files. Invalid or out-of-scope paths are
    left unchanged so the normal validator still rejects them.
    """
    config = project_config()
    configured_roots = config.get("adjacent_material_directories", [])
    root_pairs: list[tuple[str, Path]] = []
    for configured, resolved in zip(
        configured_roots,
        allowed_data_roots()[1:],
    ):
        if isinstance(configured, str):
            root_pairs.append((configured, resolved))

    remote_sources: list[dict[str, object]] = []
    external_identifiers: set[str] = set()
    repository_root = ROOT.resolve()
    for index, source in enumerate(sources, start=1):
        remote_source = dict(source)
        raw_path = source.get("local_path")
        identifier = source.get("id")
        if isinstance(raw_path, str) and raw_path:
            try:
                resolved = resolve_data_path(raw_path)
            except HarnessError:
                pass
            else:
                if not resolved.is_relative_to(repository_root):
                    for configured, external_root in root_pairs:
                        if resolved.is_relative_to(external_root):
                            identifier_text = str(
                                identifier or f"第 {index} 条"
                            )
                            external_identifiers.add(identifier_text)
                            remote_source["local_path"] = str(
                                Path(configured)
                                / ".harness-remote-profile"
                                / f"source-{index}.unmounted"
                            )
                            break
        remote_sources.append(remote_source)
    return remote_sources, external_identifiers


def _remote_source_validation_errors(
    sources: list[dict[str, object]],
) -> list[str]:
    remote_sources, external_identifiers = _remote_source_records(sources)
    errors = source_validation_errors(remote_sources)
    for index, source in enumerate(sources, start=1):
        identifier = str(source.get("id") or f"第 {index} 条")
        sha256 = source.get("sha256")
        if (
            identifier in external_identifiers
            and sha256
            and not re.fullmatch(r"[0-9a-f]{64}", str(sha256))
        ):
            errors.append(f"{identifier} sha256 格式无效")
    ignored_exact = {
        f"{identifier} sha256 与本地内容不一致"
        for identifier in external_identifiers
    } | {
        f"{identifier} content_length 与本地内容不一致"
        for identifier in external_identifiers
    }
    ignored_prefixes = tuple(
        f"{identifier} 本地文件不存在："
        for identifier in external_identifiers
    )
    return [
        error
        for error in errors
        if error not in ignored_exact
        and not error.startswith(ignored_prefixes)
    ]


def collect_validation_errors(
    *,
    check_report: bool = True,
    profile: ValidationProfile = "local",
) -> list[str]:
    if profile not in VALIDATION_PROFILES:
        raise HarnessError(f"未知校验 profile：{profile}")
    errors: list[str] = []
    config = project_config()
    tasks = load_jsonl(TASKS_PATH)
    sources = load_jsonl(SOURCES_PATH)
    logs = load_jsonl(STUDY_LOGS_PATH)
    programs = load_json(PROGRAMS_PATH)
    source_map = {
        source["id"]: source
        for source in sources
        if isinstance(source.get("id"), str)
    }

    required_paths = [
        ROOT / "README.md",
        ROOT / "AGENTS.md",
        ROOT / "CURRENT.md",
        ROOT / "init.sh",
        ROOT / "docs" / "index.md",
        ROOT / "docs" / "ARCHITECTURE.md",
        ROOT / "docs" / "OPERATING_MODEL.md",
        ROOT / "docs" / "DATA_MODEL.md",
        ROOT / "docs" / "QUALITY.md",
        ROOT / "docs" / "SECURITY.md",
        ROOT / "research",
        ROOT / "snapshots",
        ROOT / "templates",
        ROOT / "scripts" / "harnesslib" / "commands",
        ROOT / "scripts" / "harnesslib" / "validators",
    ]
    for path in required_paths:
        if not path.exists():
            errors.append(f"缺少路径：{relative(path)}")
    config_errors = project_config_validation_errors(config)
    errors.extend(config_errors)
    if not config_errors:
        if profile == "local":
            try:
                for root in allowed_data_roots()[1:]:
                    if not root.is_dir():
                        errors.append(f"配置的资料目录不存在：{root}")
            except HarnessError as exc:
                errors.append(str(exc))

        if profile == "remote":
            errors.extend(_remote_source_validation_errors(sources))
        else:
            errors.extend(source_validation_errors(sources))
        errors.extend(task_validation_errors(tasks, source_map))
        errors.extend(program_validation_errors(programs, source_map))
        errors.extend(study_log_validation_errors(logs))
    errors.extend(text_quality_errors())

    identifiers = [
        record.get("id")
        for collection in (tasks, sources, logs)
        for record in collection
        if isinstance(record.get("id"), str) and record.get("id")
    ]
    duplicates = sorted(
        identifier
        for identifier, count in Counter(identifiers).items()
        if count > 1
    )
    if duplicates:
        errors.append(f"发现重复 ID：{', '.join(duplicates)}")

    if check_report and not errors:
        expected = render_status_report()
        if not STATUS_REPORT_PATH.exists():
            errors.append("缺少生成状态报告；运行 make report")
        elif STATUS_REPORT_PATH.read_text(encoding="utf-8") != expected:
            errors.append("生成状态报告已过期；运行 make report")
    return errors
