from __future__ import annotations

import re
from collections import Counter
from typing import Any

from ..core import SOURCE_ID_PATTERN, SYLLABUS_ATOMS_PATH
from .common import validate_exact_keys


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
TEXT_FIELDS = (
    "id",
    "subject_code",
    "subject_name",
    "module_id",
    "module_name",
    "source_id",
    "official_locator",
    "title",
)
UNIT_PATTERN = re.compile(r"^U(?:[1-9]|1[0-6])$")


def _is_trimmed_nonempty_text(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
    )


def syllabus_atom_validation_errors(atoms: Any) -> list[str]:
    """Validate the generic static syllabus-atom artifact contract.

    Project-specific subject codes, source IDs, module counts and total atom
    counts intentionally live outside this reusable schema validator.
    """

    if not isinstance(atoms, list):
        return ["data/syllabus_atoms.jsonl 顶层必须是数组"]

    errors: list[str] = []
    identifiers: list[str] = []
    for index, atom in enumerate(atoms, start=1):
        if not isinstance(atom, dict):
            errors.append(
                f"data/syllabus_atoms.jsonl 第 {index} 条必须是对象"
            )
            continue
        errors.extend(
            validate_exact_keys(
                atom,
                SYLLABUS_ATOM_FIELDS,
                SYLLABUS_ATOMS_PATH,
                index,
            )
        )
        label = str(atom.get("id") or f"第 {index} 条")
        for field in TEXT_FIELDS:
            if not _is_trimmed_nonempty_text(atom.get(field)):
                errors.append(f"考纲 atom {label} {field} 必须是无首尾空白的非空字符串")
        identifier = atom.get("id")
        if _is_trimmed_nonempty_text(identifier):
            identifiers.append(identifier)
        source_id = atom.get("source_id")
        if (
            not isinstance(source_id, str)
            or SOURCE_ID_PATTERN.fullmatch(source_id) is None
        ):
            errors.append(f"考纲 atom {label} source_id 格式无效")

        pages = atom.get("official_pages")
        if (
            not isinstance(pages, list)
            or not pages
            or not all(
                isinstance(page, int)
                and not isinstance(page, bool)
                and page > 0
                for page in pages
            )
        ):
            errors.append(f"考纲 atom {label} official_pages 必须是非空正整数数组")
        else:
            if len(pages) != len(set(pages)):
                errors.append(f"考纲 atom {label} official_pages 不得重复")
            if pages != sorted(pages):
                errors.append(f"考纲 atom {label} official_pages 必须升序排列")

        primary_unit = atom.get("primary_unit")
        if (
            not isinstance(primary_unit, str)
            or UNIT_PATTERN.fullmatch(primary_unit) is None
        ):
            errors.append(f"考纲 atom {label} primary_unit 必须是 U1—U16")
        reinforcement_units = atom.get("reinforcement_units")
        if (
            not isinstance(reinforcement_units, list)
            or not reinforcement_units
            or not all(
                isinstance(unit, str)
                and UNIT_PATTERN.fullmatch(unit) is not None
                for unit in reinforcement_units
            )
        ):
            errors.append(
                f"考纲 atom {label} reinforcement_units "
                "必须是非空 U1—U16 字符串数组"
            )
        else:
            if len(reinforcement_units) != len(set(reinforcement_units)):
                errors.append(f"考纲 atom {label} reinforcement_units 不得重复")
            if primary_unit in reinforcement_units:
                errors.append(
                    f"考纲 atom {label} primary_unit 不得重复出现在 "
                    "reinforcement_units"
                )

    duplicate_ids = sorted(
        identifier
        for identifier, count in Counter(identifiers).items()
        if count > 1
    )
    if duplicate_ids:
        errors.append("考纲 atom ID 重复：" + ", ".join(duplicate_ids))
    return errors
