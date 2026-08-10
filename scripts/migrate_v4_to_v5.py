#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from harnesslib.core import ROOT, HarnessError
from harnesslib.domain import write_status_report
from harnesslib.migration_v5 import run_v4_to_v5
from harnesslib.validation import collect_validation_errors


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="显式迁移结构化研究 harness：schema v4 → v5",
    )
    parser.add_argument(
        "--syllabus-atoms",
        type=Path,
        help="项目专属的 v5 syllabus_atoms.jsonl（v4 中尚不存在时必需）",
    )
    parser.add_argument(
        "--admission-monitoring",
        type=Path,
        help=(
            "项目专属的 v5 admission_monitoring.json；"
            "source-mode v4 仓库中尚不存在时必需"
        ),
    )
    parser.add_argument(
        "--research-category",
        action="append",
        dest="research_categories",
        help="v4 配置缺少 research_categories 时显式提供，可重复",
    )
    parser.add_argument(
        "--public-projection-config",
        type=Path,
        help="v4 配置缺少 public_projection 时提供其完整 JSON 对象",
    )
    return parser


def _read_optional_bytes(path: Path | None, label: str) -> bytes | None:
    if path is None:
        return None
    try:
        return path.read_bytes()
    except OSError as exc:
        raise HarnessError(f"无法读取 {label}：{path}") from exc


def _read_projection(path: Path | None) -> dict[str, object] | None:
    if path is None:
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HarnessError(
            f"public projection 配置不是可读的 JSON：{path}"
        ) from exc
    if not isinstance(value, dict):
        raise HarnessError("public projection 配置顶层必须是对象")
    return value


def main(argv: list[str] | None = None) -> int:
    try:
        arguments = _parser().parse_args(argv)
        outcome = run_v4_to_v5(
            ROOT,
            validate_target=lambda: collect_validation_errors(
                check_report=False,
                profile="remote",
            ),
            finalize=write_status_report,
            syllabus_atoms_content=_read_optional_bytes(
                arguments.syllabus_atoms,
                "syllabus atoms",
            ),
            admission_monitoring_content=_read_optional_bytes(
                arguments.admission_monitoring,
                "admission monitoring",
            ),
            research_categories=arguments.research_categories,
            public_projection=_read_projection(
                arguments.public_projection_config
            ),
        )
        if outcome == "already_v5":
            print("数据已经是 schema v5，无需迁移。")
            return 0
        if outcome == "already_complete":
            print("v4→v5 迁移此前已完成；当前 v5 数据已校验。")
            return 0
        action = "完成" if outcome == "prepared_and_applied" else "续跑完成"
        print(f"v4→v5 迁移{action}，数据已校验。")
        return 0
    except HarnessError as exc:
        print(f"错误：{exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
