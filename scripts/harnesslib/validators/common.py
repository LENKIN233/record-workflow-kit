from __future__ import annotations

from pathlib import Path
from typing import AbstractSet, Any

from ..core import relative


def validate_exact_keys(
    record: dict[str, Any],
    keys: AbstractSet[str],
    path: Path,
    index: int | None = None,
    *,
    label: str | None = None,
) -> list[str]:
    location = label or relative(path)
    if index is not None:
        location = f"{location} 第 {index} 条"
    record_keys = set(record)
    errors: list[str] = []
    missing = sorted(keys - record_keys)
    if missing:
        errors.append(f"{location} 缺少字段：{', '.join(missing)}")
    unknown = sorted(record_keys - keys)
    if unknown:
        errors.append(f"{location} 包含未知字段：{', '.join(unknown)}")
    return errors


def validate_required_keys(
    record: dict[str, Any],
    keys: AbstractSet[str],
    path: Path,
    index: int,
) -> list[str]:
    missing = sorted(keys - record.keys())
    if not missing:
        return []
    return [f"{relative(path)} 第 {index} 条缺少字段：{', '.join(missing)}"]
