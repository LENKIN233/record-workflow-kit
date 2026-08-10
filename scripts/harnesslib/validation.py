from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Literal

from .core import (
    ADMISSION_MONITORING_PATH,
    LEARNING_RECORDS_PATH,
    PROGRAMS_PATH,
    ROOT,
    SOURCES_PATH,
    STATUS_REPORT_PATH,
    STUDY_LOGS_PATH,
    SYLLABUS_ATOMS_PATH,
    TASKS_PATH,
    HarnessError,
    admission_monitoring_enabled,
    allowed_data_roots,
    load_json,
    load_jsonl,
    now,
    parse_datetime,
    project_config,
    relative,
    resolve_data_path,
    today,
)
from .domain import render_status_report
from .validators.common import validate_required_keys
from .validators.config import project_config_validation_errors
from .validators.programs import (
    admission_lifecycle_batch_digest,
    program_projection_digest,
    program_validation_errors,
)
from .validators.learning import learning_record_validation_errors
from .validators.repository import markdown_link_errors, text_quality_errors
from .validators.sources import source_validation_errors
from .validators.study import study_log_validation_errors
from .validators.syllabus import syllabus_atom_validation_errors
from .validators.tasks import task_validation_errors

__all__ = [
    "VALIDATION_PROFILES",
    "collect_validation_errors",
    "load_admission_catalog_context",
    "external_source_reference_ids",
    "project_config_validation_errors",
    "program_validation_errors",
    "admission_lifecycle_batch_digest",
    "program_projection_digest",
    "program_lifecycle_monitoring_errors",
    "monitor_check_fingerprint_errors",
    "admission_monitoring_archive_errors",
    "learning_record_validation_errors",
    "markdown_link_errors",
    "source_validation_errors",
    "study_log_validation_errors",
    "syllabus_atom_validation_errors",
    "task_validation_errors",
    "admission_monitoring_validation_errors",
    "approved_catalog_source_id",
    "derive_monitor_status",
    "annual_material_status",
    "text_quality_errors",
    "validate_required_keys",
]

ValidationProfile = Literal["local", "remote"]
VALIDATION_PROFILES: tuple[ValidationProfile, ...] = ("local", "remote")


def admission_monitoring_validation_errors(
    data: Any,
    source_map: dict[str, dict[str, Any]],
    *,
    current_date: date,
    historical: bool = False,
) -> list[str]:
    from .validators.admissions import admission_monitoring_validation_errors as validate

    return validate(
        data,
        source_map,
        current_date=current_date,
        current_time=now(),
        historical=historical,
    )


def derive_monitor_status(
    data: Any,
    as_of: date,
) -> dict[str, dict[str, Any]]:
    from .validators.admissions import derive_monitor_status as derive

    return derive(data, as_of)


def approved_catalog_source_id(data: Any, as_of: date) -> str | None:
    from .validators.admissions import approved_catalog_source_id as approved

    return approved(data, as_of)


def annual_material_status(data: Any, as_of: date) -> str:
    from .validators.admissions import annual_material_status as derive

    return derive(data, as_of)


def monitor_check_fingerprint_errors(
    monitoring: dict[str, Any],
    source_map: dict[str, dict[str, Any]],
    *,
    target_year: int,
) -> list[str]:
    """Recompute monitor digests from immutable source snapshots.

    The pure schema validator cannot perform filesystem I/O.  The production
    context therefore replays each check so direct JSON edits cannot bypass
    the CLI's fingerprint binding.  Catalogs use normalized semantics; other
    materials use a conservative byte digest until a canonicalizer exists.
    """

    from .admissions import (
        AdmissionCatalogError,
        admission_catalog_fingerprint,
        observation_bundle_fingerprint,
        parse_admission_catalog,
    )

    monitors = {
        monitor.get("id"): monitor
        for monitor in monitoring.get("monitors", [])
        if isinstance(monitor, dict) and isinstance(monitor.get("id"), str)
    }
    errors: list[str] = []
    for check in monitoring.get("checks", []):
        if not isinstance(check, dict):
            continue
        monitor = monitors.get(check.get("monitor_id"))
        if not isinstance(monitor, dict):
            continue
        outcome = check.get("outcome")
        if (
            monitor.get("material_type") == "program_catalog"
            and outcome in {"published", "changed", "unchanged"}
        ):
            if outcome == "unchanged":
                observed = check.get("observed_source_ids")
                source_id = (
                    observed[0]
                    if isinstance(observed, list) and len(observed) == 1
                    else None
                )
            else:
                source_id = check.get("material_source_id")
            if not isinstance(source_id, str):
                continue
            source = source_map.get(source_id)
            snapshot_path = (
                source.get("snapshot_path")
                if isinstance(source, dict)
                else None
            )
            if not isinstance(snapshot_path, str) or not snapshot_path:
                errors.append(
                    f"目录 check {check.get('id')} 的来源 {source_id} "
                    "缺少不可变快照"
                )
                continue
            try:
                path = resolve_data_path(snapshot_path, snapshot_only=True)
                catalog = parse_admission_catalog(
                    path.read_text(encoding="utf-8"),
                    target_program_codes=monitoring["target_program_codes"],
                    source_id=source_id,
                    year=target_year,
                    unit_code=monitoring["institution_code"],
                )
                expected = admission_catalog_fingerprint(catalog)
            except (
                HarnessError,
                OSError,
                UnicodeError,
                AdmissionCatalogError,
                KeyError,
                TypeError,
            ) as exc:
                errors.append(
                    f"目录 check {check.get('id')} 的来源 {source_id} "
                    f"无法规范化：{exc}"
                )
                continue
            if check.get("semantic_fingerprint") != expected:
                errors.append(
                    f"目录 check {check.get('id')} 的 semantic_fingerprint "
                    f"与规范化快照 {source_id} 不一致"
                )
            continue

        observed = check.get("observed_source_ids")
        if not isinstance(observed, list) or not observed:
            continue
        source_digests: list[str] = []
        missing_digest = False
        for source_id in observed:
            source = source_map.get(source_id) if isinstance(source_id, str) else None
            digest = source.get("sha256") if isinstance(source, dict) else None
            if not isinstance(digest, str) or len(digest) != 64:
                errors.append(
                    f"monitor check {check.get('id')} 的观察来源 {source_id} "
                    "缺少 SHA-256"
                )
                missing_digest = True
                continue
            source_digests.append(digest)
        if missing_digest or not source_digests:
            continue
        try:
            expected = observation_bundle_fingerprint(source_digests)
        except AdmissionCatalogError as exc:
            errors.append(
                f"monitor check {check.get('id')} 的观察快照指纹无效：{exc}"
            )
            continue
        if check.get("semantic_fingerprint") != expected:
            errors.append(
                f"monitor check {check.get('id')} 的 semantic_fingerprint "
                "与观察快照字节指纹不一致"
            )
    return errors


def admission_monitoring_archive_errors(
    monitoring: Any,
    source_map: dict[str, dict[str, Any]],
    *,
    current_date: date,
) -> list[str]:
    """Validate every archive promised by the current monitor ledger.

    Lifecycle batches are optional and therefore cannot be the authority for
    archive retention.  The current monitoring artifact carries the complete
    year range and exact byte digest instead.  Each archived artifact must in
    turn preserve the preceding ledger prefix and pass the full historical
    monitor and immutable-snapshot fingerprint checks.
    """

    if not isinstance(monitoring, dict):
        return []
    archive_start_year = monitoring.get("archive_start_year")
    archive_history = monitoring.get("archive_history")
    if (
        not isinstance(archive_start_year, int)
        or isinstance(archive_start_year, bool)
        or not isinstance(archive_history, list)
    ):
        return []

    errors: list[str] = []
    for index, entry in enumerate(archive_history):
        if not isinstance(entry, dict):
            continue
        archive_year = entry.get("year")
        expected_digest = entry.get("sha256")
        if (
            not isinstance(archive_year, int)
            or isinstance(archive_year, bool)
            or not isinstance(expected_digest, str)
        ):
            continue
        archive_label = f"{archive_year} 年 monitor 归档"
        archive_path = resolve_data_path(
            f"data/admission_monitoring_archive/{archive_year}.json"
        )
        if not archive_path.is_file():
            errors.append(f"缺少 {archive_label}")
            continue
        try:
            archive_bytes = archive_path.read_bytes()
        except OSError as exc:
            errors.append(f"{archive_label}无法读取：{exc}")
            continue
        actual_digest = hashlib.sha256(archive_bytes).hexdigest()
        if actual_digest != expected_digest:
            errors.append(
                f"{archive_label} SHA-256 与 archive_history 不一致"
            )
        try:
            archived = json.loads(archive_bytes.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            errors.append(f"{archive_label}不是有效 UTF-8 JSON：{exc}")
            continue
        if not isinstance(archived, dict):
            errors.append(f"{archive_label}顶层必须是对象")
            continue
        if archived.get("target_admission_year") != archive_year:
            errors.append(f"{archive_label}的 target_admission_year 不一致")
        if archived.get("archive_start_year") != archive_start_year:
            errors.append(
                f"{archive_label}的 archive_start_year 与当前账本不一致"
            )
        expected_prefix = archive_history[:index]
        if archived.get("archive_history") != expected_prefix:
            errors.append(f"{archive_label}未保存当前账本的完整前缀")

        archive_validation_errors = admission_monitoring_validation_errors(
            archived,
            source_map,
            current_date=current_date,
            historical=True,
        )
        archive_validation_errors.extend(
            monitor_check_fingerprint_errors(
                archived,
                source_map,
                target_year=archive_year,
            )
        )
        errors.extend(
            f"{archive_label}无效：{error}"
            for error in archive_validation_errors
        )
    return errors


def program_lifecycle_monitoring_errors(
    programs: Any,
    monitoring: Any,
    source_map: dict[str, dict[str, Any]],
) -> list[str]:
    """Bind each status-event batch to the authoritative catalog check."""

    if not isinstance(programs, dict) or not isinstance(monitoring, dict):
        return []
    lifecycle = programs.get("admission_lifecycle")
    batches = lifecycle.get("batches") if isinstance(lifecycle, dict) else None
    if not isinstance(batches, list):
        return []
    monitoring_year = monitoring.get("target_admission_year")
    errors: list[str] = []
    for batch in batches:
        if not isinstance(batch, dict):
            continue
        transitions = batch.get("transitions")
        transition_years = {
            transition.get("applicable_year")
            for transition in transitions
            if isinstance(transition, dict)
            and isinstance(transition.get("applicable_year"), int)
        } if isinstance(transitions, list) else set()
        catalog_programs: dict[str, dict[str, Any]] = {}
        catalog_fingerprint = None
        catalog_source_id = batch.get("catalog_source_id")
        catalog_source = (
            source_map.get(catalog_source_id)
            if isinstance(catalog_source_id, str)
            else None
        )
        catalog_year = batch.get("admission_year")
        snapshot_path = (
            catalog_source.get("snapshot_path")
            if isinstance(catalog_source, dict)
            else None
        )
        if (
            isinstance(catalog_source_id, str)
            and isinstance(catalog_year, int)
            and isinstance(snapshot_path, str)
            and snapshot_path
        ):
            # The generic public fixture does not project the private,
            # institution-specific admissions parser.  Keep that optional
            # dependency behind the only branch that actually needs it.
            from .admissions import (
                AdmissionCatalogError,
                admission_catalog_fingerprint,
                parse_admission_catalog,
            )

            try:
                path = resolve_data_path(snapshot_path, snapshot_only=True)
                catalog = parse_admission_catalog(
                    path.read_text(encoding="utf-8"),
                    target_program_codes=batch["target_program_codes"],
                    source_id=catalog_source_id,
                    year=catalog_year,
                    unit_code=batch["institution_code"],
                )
                catalog_programs = {
                    program["code"]: program
                    for program in catalog["programs"]
                }
                catalog_fingerprint = admission_catalog_fingerprint(catalog)
            except (
                HarnessError,
                OSError,
                UnicodeError,
                AdmissionCatalogError,
                KeyError,
                TypeError,
            ) as exc:
                errors.append(
                    f"状态事件批次 {batch.get('id')} 的目录来源无法规范化：{exc}"
                )
        if isinstance(transitions, list) and catalog_programs:
            for transition in transitions:
                if not isinstance(transition, dict):
                    continue
                code = transition.get("program_code")
                action = transition.get("action")
                catalog_program = catalog_programs.get(code)
                expected_status = (
                    "not_listed" if action == "retire" else "active"
                )
                if (
                    not isinstance(catalog_program, dict)
                    or catalog_program.get("admission_status")
                    != expected_status
                ):
                    errors.append(
                        f"状态事件批次 {batch.get('id')} 的 {action} {code} "
                        f"未被所引目录证明为 {expected_status}"
                    )
        is_historical_batch = (
            isinstance(monitoring_year, int)
            and isinstance(catalog_year, int)
            and catalog_year < monitoring_year
        )
        binding_monitoring = monitoring
        if is_historical_batch:
            archive_path = resolve_data_path(
                f"data/admission_monitoring_archive/{catalog_year}.json"
            )
            if not archive_path.is_file():
                errors.append(
                    f"状态事件批次 {batch.get('id')} 缺少 "
                    f"{catalog_year} 年 monitor 归档"
                )
                continue
            try:
                archived = load_json(archive_path)
            except (HarnessError, OSError, ValueError) as exc:
                errors.append(
                    f"状态事件批次 {batch.get('id')} 的历史 "
                    f"monitor 归档无法读取：{exc}"
                )
                continue
            if (
                not isinstance(archived, dict)
                or archived.get("target_admission_year") != catalog_year
            ):
                errors.append(
                    f"状态事件批次 {batch.get('id')} 的历史 "
                    "monitor 归档年度不一致"
                )
                continue
            archive_errors = admission_monitoring_validation_errors(
                archived,
                source_map,
                current_date=today(),
                historical=True,
            )
            if not archive_errors:
                archive_errors.extend(
                    monitor_check_fingerprint_errors(
                        archived,
                        source_map,
                        target_year=catalog_year,
                    )
                )
            if archive_errors:
                errors.extend(
                    f"状态事件批次 {batch.get('id')} 的历史 "
                    f"monitor 归档无效：{error}"
                    for error in archive_errors
                )
                continue
            binding_monitoring = archived
        binding_contract = binding_monitoring.get("catalog_diff_contract")
        binding_authoritative_monitor_id = (
            binding_contract.get("authoritative_monitor_id")
            if isinstance(binding_contract, dict)
            else None
        )
        binding_checks = {
            check.get("id"): check
            for check in binding_monitoring.get("checks", [])
            if isinstance(check, dict) and isinstance(check.get("id"), str)
        }
        if batch.get("institution_code") != binding_monitoring.get(
            "institution_code"
        ):
            errors.append(
                f"状态事件批次 {batch.get('id')} 的单位代码与所属年度 monitor 不一致"
            )
        if batch.get("target_program_codes") != binding_monitoring.get(
            "target_program_codes"
        ):
            errors.append(
                f"状态事件批次 {batch.get('id')} 的目标专业集合与所属年度 monitor 不一致"
            )
        check_id = batch.get("monitor_check_id")
        check = binding_checks.get(check_id)
        if not isinstance(check, dict):
            errors.append(
                f"状态事件批次 {batch.get('id')} 引用不存在的 monitor check："
                f"{check_id}"
            )
            continue
        if check.get("monitor_id") != binding_authoritative_monitor_id:
            errors.append(
                f"状态事件批次 {batch.get('id')} 未绑定 authoritative "
                "program_catalog monitor"
            )
        if check.get("outcome") not in {"published", "unchanged"}:
            errors.append(
                f"状态事件批次 {batch.get('id')} 只能绑定 published "
                "或 unchanged 目录 check"
            )
        if check.get("material_source_id") != batch.get("catalog_source_id"):
            errors.append(
                f"状态事件批次 {batch.get('id')} 的目录来源与 monitor check 不一致"
            )
        if (
            isinstance(catalog_fingerprint, str)
            and check.get("semantic_fingerprint") != catalog_fingerprint
        ):
            errors.append(
                f"状态事件批次 {batch.get('id')} 的目录内容与 monitor check 指纹不一致"
            )
        try:
            recorded_at = parse_datetime(batch.get("recorded_at"), "recorded_at")
            check_created_at = parse_datetime(
                check.get("created_at"),
                "created_at",
            )
            if recorded_at < check_created_at:
                errors.append(
                    f"状态事件批次 {batch.get('id')} 不能早于所引 monitor check"
                )
        except HarnessError:
            pass
    return errors


def load_admission_catalog_context(
    source_map: dict[str, dict[str, Any]],
    *,
    as_of: date,
) -> tuple[dict[str, Any] | None, str | None, dict[str, Any] | None, list[str]]:
    """Load and parse the monitor-approved target-year catalog, if any.

    The approval decision is derived from immutable check events.  A source ID
    is not enough: promotion additionally requires a verified official target-
    year snapshot that passes the fail-closed generic catalog parser.
    """

    if not admission_monitoring_enabled():
        return None, None, None, []
    from .admissions import AdmissionCatalogError, parse_admission_catalog
    if not ADMISSION_MONITORING_PATH.exists():
        return None, None, None, [
            f"缺少路径：{relative(ADMISSION_MONITORING_PATH)}"
        ]
    monitoring = load_json(ADMISSION_MONITORING_PATH)
    monitor_errors = admission_monitoring_validation_errors(
        monitoring,
        source_map,
        current_date=as_of,
    )
    if not isinstance(monitoring, dict):
        return None, None, None, monitor_errors
    config = project_config()
    target_year = config["exam_cycle"]["admission_year"]
    if monitoring.get("target_admission_year") != target_year:
        monitor_errors.append(
            "data/admission_monitoring.json target_admission_year "
            f"必须为 {target_year}"
        )
    if not monitor_errors:
        monitor_errors.extend(
            monitor_check_fingerprint_errors(
                monitoring,
                source_map,
                target_year=target_year,
            )
        )
    if not monitor_errors:
        monitor_errors.extend(
            admission_monitoring_archive_errors(
                monitoring,
                source_map,
                current_date=as_of,
            )
        )
    statuses = derive_monitor_status(monitoring, as_of)
    for status in statuses.values():
        if status.get("due_status") == "overdue":
            monitor_errors.append(
                f"招生材料 monitor {status.get('monitor_id')} 已逾期："
                f"next_check_on={status.get('next_check_on')}"
            )
    if monitor_errors:
        return monitoring, None, None, monitor_errors

    approved_source_id = approved_catalog_source_id(monitoring, as_of)
    if approved_source_id is None:
        return monitoring, None, None, []
    source = source_map.get(approved_source_id)
    if not isinstance(source, dict):
        return monitoring, None, None, [
            f"批准目录来源不存在：{approved_source_id}"
        ]
    context_errors: list[str] = []
    if source.get("status") != "verified":
        context_errors.append(
            f"批准目录来源必须为 verified：{approved_source_id}"
        )
    if source.get("kind") != "official":
        context_errors.append(
            f"批准目录来源必须为 official：{approved_source_id}"
        )
    if source.get("applicable_year") != target_year:
        context_errors.append(
            f"批准目录来源适用年份必须为 {target_year}：{approved_source_id}"
        )
    contract = monitoring.get("catalog_diff_contract")
    authoritative_monitor_id = (
        contract.get("authoritative_monitor_id")
        if isinstance(contract, dict)
        else None
    )
    authoritative_monitor = next(
        (
            monitor
            for monitor in monitoring.get("monitors", [])
            if isinstance(monitor, dict)
            and monitor.get("id") == authoritative_monitor_id
        ),
        None,
    )
    if (
        isinstance(authoritative_monitor, dict)
        and source.get("publisher") != authoritative_monitor.get("publisher")
    ):
        context_errors.append(
            "批准目录来源发布主体与 authoritative program_catalog monitor 不一致："
            f"{approved_source_id}"
        )
    snapshot_path = source.get("snapshot_path")
    if not isinstance(snapshot_path, str) or not snapshot_path:
        context_errors.append(
            f"批准目录来源必须有仓库内不可变快照：{approved_source_id}"
        )
    if context_errors:
        return monitoring, None, None, context_errors
    try:
        catalog_path = resolve_data_path(snapshot_path, snapshot_only=True)
        html = catalog_path.read_text(encoding="utf-8")
        catalog = parse_admission_catalog(
            html,
            target_program_codes=monitoring["target_program_codes"],
            source_id=approved_source_id,
            year=target_year,
            unit_code=monitoring["institution_code"],
        )
    except (HarnessError, OSError, UnicodeError, AdmissionCatalogError) as exc:
        return monitoring, None, None, [
            f"批准目录 {approved_source_id} 无法规范化：{exc}"
        ]
    return monitoring, approved_source_id, catalog, []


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
    learning_records = load_jsonl(LEARNING_RECORDS_PATH)
    syllabus_atoms = load_jsonl(SYLLABUS_ATOMS_PATH)
    programs = load_json(PROGRAMS_PATH)
    source_map = {
        source["id"]: source
        for source in sources
        if isinstance(source.get("id"), str)
    }
    learning_record_map = {
        record["id"]: record
        for record in learning_records
        if isinstance(record.get("id"), str)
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
        LEARNING_RECORDS_PATH,
        SYLLABUS_ATOMS_PATH,
    ]
    monitoring_enabled = admission_monitoring_enabled(config)
    if monitoring_enabled:
        required_paths.append(ADMISSION_MONITORING_PATH)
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
        syllabus_errors = syllabus_atom_validation_errors(syllabus_atoms)
        errors.extend(syllabus_errors)
        if not syllabus_errors:
            errors.extend(
                learning_record_validation_errors(
                    learning_records,
                    syllabus_atoms,
                    source_map,
                )
            )
        errors.extend(
            task_validation_errors(
                tasks,
                source_map,
                learning_record_map,
            )
        )
        approved_source_id = None
        approved_catalog = None
        monitoring_context = None
        if monitoring_enabled:
            (
                monitoring_context,
                approved_source_id,
                approved_catalog,
                monitoring_errors,
            ) = load_admission_catalog_context(source_map, as_of=today())
            errors.extend(monitoring_errors)
            errors.extend(
                program_lifecycle_monitoring_errors(
                    programs,
                    monitoring_context,
                    source_map,
                )
            )
        errors.extend(
            program_validation_errors(
                programs,
                source_map,
                approved_catalog_source_id=approved_source_id,
                approved_catalog=approved_catalog,
                require_catalog_gate=monitoring_enabled,
                require_lifecycle_gate=monitoring_enabled,
            )
        )
        errors.extend(study_log_validation_errors(logs))
    errors.extend(text_quality_errors())

    identifiers = [
        record.get("id")
        for collection in (tasks, sources, logs, learning_records)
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
