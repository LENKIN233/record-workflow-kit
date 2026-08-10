from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .core import (
    HarnessError,
    SOURCE_ID_PATTERN,
    atomic_write_bytes,
    atomic_write_text,
    file_lock,
    validate_url,
)


MIGRATION_NAME = "v3-to-v4"
V4_HARNESS_VERSION = "0.5.0"
MANIFEST_VERSION = 1
FIELD_EVIDENCE_KEYS = frozenset(
    {
        "identity",
        "research_directions",
        "exam_subjects",
        "verification_status",
    }
)
APPLY_ORDER = (
    "data/sources.jsonl",
    "data/programs.json",
    "config/project.json",
)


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


def load_evidence_map(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise HarnessError(f"evidence map 不存在：{path}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HarnessError(f"evidence map 不是有效 UTF-8 JSON：{path}") from exc
    if not isinstance(value, dict):
        raise HarnessError("evidence map 顶层必须是对象")
    return value


def load_redirect_chain_map(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise HarnessError(f"redirect chain map 不存在：{path}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HarnessError(
            f"redirect chain map 不是有效 UTF-8 JSON：{path}"
        ) from exc
    if not isinstance(value, dict):
        raise HarnessError("redirect chain map 顶层必须是对象")
    return value


def _validate_field_evidence(
    raw: Any,
    *,
    program_key: str,
    legacy_source_ids: list[Any],
) -> dict[str, list[dict[str, str]]]:
    if (
        not legacy_source_ids
        or not all(
            isinstance(item, str)
            and item.strip()
            and SOURCE_ID_PATTERN.fullmatch(item)
            for item in legacy_source_ids
        )
        or len(legacy_source_ids) != len(set(legacy_source_ids))
    ):
        raise HarnessError(
            f"{program_key} 的原 source_ids 必须是非空、唯一、格式有效的字符串数组"
        )
    if not isinstance(raw, dict) or set(raw) != FIELD_EVIDENCE_KEYS:
        raise HarnessError(
            f"{program_key} 的 evidence map 必须且只能包含："
            + "、".join(sorted(FIELD_EVIDENCE_KEYS))
        )
    normalized: dict[str, list[dict[str, str]]] = {}
    referenced_ids: list[str] = []
    for field in sorted(FIELD_EVIDENCE_KEYS):
        entries = raw[field]
        if not isinstance(entries, list) or not entries:
            raise HarnessError(f"{program_key} 的 {field} 证据必须是非空数组")
        normalized_entries: list[dict[str, str]] = []
        for index, entry in enumerate(entries, start=1):
            if not isinstance(entry, dict) or set(entry) != {
                "source_id",
                "locator",
            }:
                raise HarnessError(
                    f"{program_key} 的 {field} 第 {index} 条证据"
                    "必须且只能包含 source_id、locator"
                )
            source_id = entry.get("source_id")
            locator = entry.get("locator")
            if not isinstance(source_id, str) or not source_id.strip():
                raise HarnessError(
                    f"{program_key} 的 {field} 第 {index} 条 source_id 不能为空"
                )
            if not SOURCE_ID_PATTERN.fullmatch(source_id.strip()):
                raise HarnessError(
                    f"{program_key} 的 {field} 第 {index} 条 source_id 格式无效"
                )
            if not isinstance(locator, str) or not locator.strip():
                raise HarnessError(
                    f"{program_key} 的 {field} 第 {index} 条 locator 不能为空"
                )
            normalized_entries.append(
                {
                    "source_id": source_id.strip(),
                    "locator": locator.strip(),
                }
            )
            referenced_ids.append(source_id.strip())
        if len(
            {
                (entry["source_id"], entry["locator"])
                for entry in normalized_entries
            }
        ) != len(normalized_entries):
            raise HarnessError(f"{program_key} 的 {field} 证据存在重复项")
        normalized[field] = normalized_entries
    legacy_ids = set(legacy_source_ids)
    if set(referenced_ids) != legacy_ids:
        raise HarnessError(
            f"{program_key} 的字段证据来源集合必须与原 source_ids 完全一致"
        )
    return normalized


def _target_config(original: bytes) -> bytes:
    config = _load_json_bytes(original, "config/project.json")
    if not isinstance(config, dict):
        raise HarnessError("config/project.json 顶层必须是对象")
    if config.get("schema_version") != 3:
        raise HarnessError("v3→v4 迁移要求 config schema_version 为 3")
    migrated = {
        **config,
        "schema_version": 4,
        "harness_version": V4_HARNESS_VERSION,
    }
    return _json_bytes(migrated)


def _validated_redirect_chain(
    source: dict[str, Any],
    redirect_chain_map: dict[str, Any],
) -> list[str]:
    identifier = source.get("id")
    original_url = source.get("url")
    final_url = source.get("final_url")
    if not isinstance(original_url, str) or not original_url:
        return []
    if not isinstance(final_url, str) or not final_url:
        return []
    if not isinstance(identifier, str) or not identifier:
        raise HarnessError("有 final_url 的 v3 来源缺少有效 id")
    if identifier not in redirect_chain_map:
        raise HarnessError(
            f"网络来源 {identifier} 的历史跳转链无法从 v3 推断；"
            "必须用 --redirect-chain-map 显式提供"
        )
    raw_chain = redirect_chain_map[identifier]
    if (
        not isinstance(raw_chain, list)
        or not raw_chain
        or len(raw_chain) > 6
        or not all(isinstance(item, str) for item in raw_chain)
    ):
        raise HarnessError(
            f"{identifier} 的 redirect chain 必须是 1–6 个 URL 的数组"
        )
    if raw_chain[0] != original_url or raw_chain[-1] != final_url:
        raise HarnessError(
            f"{identifier} 的 redirect chain 首尾必须匹配 url/final_url"
        )
    for redirect_url in raw_chain:
        validate_url(redirect_url)
    return list(raw_chain)


def _target_sources(
    original: bytes,
    redirect_chain_map: dict[str, Any],
) -> bytes:
    sources = _load_jsonl_bytes(original, "data/sources.jsonl")
    migrated: list[dict[str, Any]] = []
    used_chain_keys: set[str] = set()
    for source in sources:
        if "redirect_chain" in source:
            raise HarnessError(
                "v3 来源不应已有 redirect_chain；"
                "若曾部分迁移，请保留 migration manifest 后重试"
            )
        chain = _validated_redirect_chain(source, redirect_chain_map)
        if chain and isinstance(source.get("id"), str):
            used_chain_keys.add(source["id"])
        migrated.append({**source, "redirect_chain": chain})
    extra_keys = sorted(set(redirect_chain_map) - used_chain_keys)
    if extra_keys:
        raise HarnessError(
            "redirect chain map 含有不需要迁移的来源："
            + "、".join(extra_keys)
        )
    return _jsonl_bytes(migrated)


def _target_programs(
    original: bytes,
    evidence_map: dict[str, Any],
) -> bytes:
    programs_data = _load_json_bytes(original, "data/programs.json")
    if not isinstance(programs_data, dict):
        raise HarnessError("data/programs.json 顶层必须是对象")
    if programs_data.get("schema_version") != 3:
        raise HarnessError("v3→v4 迁移要求 programs schema_version 为 3")
    programs = programs_data.get("programs")
    if not isinstance(programs, list):
        raise HarnessError("data/programs.json programs 必须是数组")
    expected_keys: set[str] = set()
    migrated_programs: list[dict[str, Any]] = []
    for program in programs:
        if not isinstance(program, dict):
            raise HarnessError("v3 program 必须是对象")
        key = f"{program.get('code')}/{program.get('applicable_year')}"
        expected_keys.add(key)
        if key not in evidence_map:
            raise HarnessError(
                f"非空实体台账迁移需要 --evidence-map，缺少 {key}"
            )
        legacy_source_ids = program.get("source_ids")
        if not isinstance(legacy_source_ids, list):
            raise HarnessError(f"{key} 的原 source_ids 必须是数组")
        field_evidence = _validate_field_evidence(
            evidence_map[key],
            program_key=key,
            legacy_source_ids=legacy_source_ids,
        )
        migrated = {
            key_name: value
            for key_name, value in program.items()
            if key_name != "source_ids"
        }
        migrated["field_evidence"] = field_evidence
        migrated_programs.append(migrated)
    extra_keys = sorted(set(evidence_map) - expected_keys)
    if extra_keys:
        raise HarnessError(
            "evidence map 含有不存在的实体：" + "、".join(extra_keys)
        )
    migrated_document = {
        **programs_data,
        "schema_version": 4,
        "programs": migrated_programs,
    }
    return _json_bytes(migrated_document)


def _manifest_paths(root: Path) -> tuple[Path, Path]:
    state_directory = root / ".harness-migrations" / MIGRATION_NAME
    return state_directory, state_directory / "manifest.json"


def _write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    atomic_write_text(
        path,
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )


def _read_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HarnessError(f"迁移 manifest 无法读取：{path}") from exc
    if (
        not isinstance(manifest, dict)
        or set(manifest) != {
            "manifest_version",
            "migration",
            "status",
            "files",
        }
        or manifest.get("manifest_version") != MANIFEST_VERSION
        or manifest.get("migration") != MIGRATION_NAME
        or manifest.get("status")
        not in {"prepared", "applied", "rolled_back", "complete"}
        or not isinstance(manifest.get("files"), dict)
        or set(manifest["files"]) != set(APPLY_ORDER)
    ):
        raise HarnessError("迁移 manifest 格式或版本无效")
    for relative_path, entry in manifest["files"].items():
        if (
            not isinstance(entry, dict)
            or set(entry)
            != {
                "original_file",
                "original_sha256",
                "target_file",
                "target_sha256",
            }
        ):
            raise HarnessError(f"迁移 manifest 条目无效：{relative_path}")
        for hash_field in ("original_sha256", "target_sha256"):
            digest = entry.get(hash_field)
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(character not in "0123456789abcdef" for character in digest)
            ):
                raise HarnessError(
                    f"迁移 manifest 哈希无效：{relative_path} {hash_field}"
                )
    return manifest


def prepare_v3_to_v4(
    root: Path,
    *,
    evidence_map: dict[str, Any] | None = None,
    redirect_chain_map: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], bool]:
    root = root.resolve()
    state_directory, manifest_path = _manifest_paths(root)
    if manifest_path.exists():
        return _read_manifest(manifest_path), False

    original_contents: dict[str, bytes] = {}
    for relative_path in APPLY_ORDER:
        path = root / relative_path
        try:
            original_contents[relative_path] = path.read_bytes()
        except OSError as exc:
            raise HarnessError(f"无法读取迁移输入：{relative_path}") from exc

    config = _load_json_bytes(
        original_contents["config/project.json"],
        "config/project.json",
    )
    programs = _load_json_bytes(
        original_contents["data/programs.json"],
        "data/programs.json",
    )
    sources = _load_jsonl_bytes(
        original_contents["data/sources.jsonl"],
        "data/sources.jsonl",
    )
    if (
        isinstance(config, dict)
        and config.get("schema_version") == 4
        and isinstance(programs, dict)
        and programs.get("schema_version") == 4
        and all("redirect_chain" in source for source in sources)
    ):
        return {}, False

    target_contents = {
        "config/project.json": _target_config(
            original_contents["config/project.json"]
        ),
        "data/sources.jsonl": _target_sources(
            original_contents["data/sources.jsonl"],
            redirect_chain_map or {},
        ),
        "data/programs.json": _target_programs(
            original_contents["data/programs.json"],
            evidence_map or {},
        ),
    }

    state_directory.mkdir(parents=True, exist_ok=True)
    file_entries: dict[str, dict[str, str]] = {}
    for index, relative_path in enumerate(APPLY_ORDER, start=1):
        original_name = f"{index:02d}.original"
        target_name = f"{index:02d}.target"
        original = original_contents[relative_path]
        target = target_contents[relative_path]
        atomic_write_bytes(state_directory / original_name, original)
        atomic_write_bytes(state_directory / target_name, target)
        file_entries[relative_path] = {
            "original_file": original_name,
            "original_sha256": _digest(original),
            "target_file": target_name,
            "target_sha256": _digest(target),
        }
    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "migration": MIGRATION_NAME,
        "status": "prepared",
        "files": file_entries,
    }
    _write_manifest(manifest_path, manifest)
    return manifest, True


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


def apply_prepared_migration(
    root: Path,
    manifest: dict[str, Any],
) -> bool:
    root = root.resolve()
    state_directory, manifest_path = _manifest_paths(root)
    files = manifest["files"]
    if set(files) != set(APPLY_ORDER):
        raise HarnessError("迁移 manifest 的文件集合无效")

    changed = False
    for relative_path in APPLY_ORDER:
        entry = files[relative_path]
        if not isinstance(entry, dict):
            raise HarnessError(f"迁移 manifest 条目无效：{relative_path}")
        path = root / relative_path
        try:
            current = path.read_bytes()
        except OSError as exc:
            raise HarnessError(f"迁移目标无法读取：{relative_path}") from exc
        current_digest = _digest(current)
        original_digest = entry.get("original_sha256")
        target_digest = entry.get("target_sha256")
        if current_digest == target_digest:
            continue
        if current_digest != original_digest:
            raise HarnessError(
                f"{relative_path} 同时不匹配迁移前或迁移后哈希；"
                "为避免覆盖人工修改，迁移已停止"
            )
        target = _state_content(state_directory, entry, "target_file")
        if _digest(target) != target_digest:
            raise HarnessError(f"迁移 target 备份哈希不一致：{relative_path}")
        atomic_write_bytes(path, target)
        changed = True

    manifest["status"] = "applied"
    _write_manifest(manifest_path, manifest)
    return changed


def rollback_prepared_migration(
    root: Path,
    manifest: dict[str, Any],
) -> None:
    root = root.resolve()
    state_directory, manifest_path = _manifest_paths(root)
    files = manifest["files"]
    for relative_path in reversed(APPLY_ORDER):
        entry = files[relative_path]
        path = root / relative_path
        current = path.read_bytes()
        current_digest = _digest(current)
        if current_digest == entry.get("original_sha256"):
            continue
        if current_digest != entry.get("target_sha256"):
            raise HarnessError(
                f"{relative_path} 已有迁移外修改，拒绝自动回滚"
            )
        original = _state_content(state_directory, entry, "original_file")
        if _digest(original) != entry.get("original_sha256"):
            raise HarnessError(f"迁移 original 备份哈希不一致：{relative_path}")
        atomic_write_bytes(path, original)
    manifest["status"] = "rolled_back"
    _write_manifest(manifest_path, manifest)


def mark_migration_complete(root: Path, manifest: dict[str, Any]) -> None:
    _, manifest_path = _manifest_paths(root.resolve())
    manifest["status"] = "complete"
    _write_manifest(manifest_path, manifest)


def minimum_v4_validation_errors(root: Path) -> list[str]:
    """Validate the historical v4 state without importing the v5 runtime.

    The v3→v4 converter intentionally stops at an intermediate schema.  A
    current v5 checkout must therefore not run its aggregate validator or
    report renderer against that intermediate state.
    """
    root = root.resolve()
    errors: list[str] = []
    try:
        config = _load_json_bytes(
            (root / "config/project.json").read_bytes(),
            "config/project.json",
        )
        if not isinstance(config, dict) or config.get("schema_version") != 4:
            errors.append("config/project.json schema_version 必须为 4")
        elif config.get("harness_version") != V4_HARNESS_VERSION:
            errors.append(
                "config/project.json harness_version 必须为 0.5.0"
            )
    except (OSError, HarnessError) as exc:
        errors.append(str(exc))
    try:
        programs = _load_json_bytes(
            (root / "data/programs.json").read_bytes(),
            "data/programs.json",
        )
        if not isinstance(programs, dict) or programs.get("schema_version") != 4:
            errors.append("data/programs.json schema_version 必须为 4")
    except (OSError, HarnessError) as exc:
        errors.append(str(exc))
    try:
        sources = _load_jsonl_bytes(
            (root / "data/sources.jsonl").read_bytes(),
            "data/sources.jsonl",
        )
        if any("redirect_chain" not in source for source in sources):
            errors.append("data/sources.jsonl v4 记录缺少 redirect_chain")
    except (OSError, HarnessError) as exc:
        errors.append(str(exc))
    return errors


def run_v3_to_v4(
    root: Path,
    *,
    evidence_map_path: Path | None = None,
    redirect_chain_map_path: Path | None = None,
    validate_target: Callable[[], list[str]],
    finalize: Callable[[], None],
) -> str:
    root = root.resolve()
    with file_lock(root / ".harness.lock"):
        manifest, prepared_now = prepare_v3_to_v4(
            root,
            evidence_map=load_evidence_map(evidence_map_path),
            redirect_chain_map=load_redirect_chain_map(
                redirect_chain_map_path
            ),
        )
        if not manifest:
            errors = validate_target()
            if errors:
                raise HarnessError(
                    "现有 v4 数据未通过校验：\n- " + "\n- ".join(errors)
                )
            finalize()
            return "already_v4"
        if manifest.get("status") == "complete":
            errors = validate_target()
            if errors:
                raise HarnessError(
                    "已完成迁移后的当前 v4 数据未通过校验：\n- "
                    + "\n- ".join(errors)
                )
            finalize()
            return "already_complete"
        apply_prepared_migration(root, manifest)
        errors = validate_target()
        if errors:
            rollback_prepared_migration(root, manifest)
            raise HarnessError(
                "v4 数据未通过迁移后校验，已回滚：\n- "
                + "\n- ".join(errors)
            )
        finalize()
        mark_migration_complete(root, manifest)
        return "prepared_and_applied" if prepared_now else "resumed"
