#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from harnesslib.core import ROOT, HarnessError
from harnesslib.domain import write_status_report
from harnesslib.migrations import run_v3_to_v4
from harnesslib.validation import collect_validation_errors


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="显式迁移结构化研究 harness 数据：schema v3 → v4",
    )
    parser.add_argument(
        "--evidence-map",
        type=Path,
        help=(
            "非空实体台账必需的字段证据 JSON；"
            "空台账迁移不得提供无关条目"
        ),
    )
    parser.add_argument(
        "--redirect-chain-map",
        type=Path,
        help=(
            "存在已取证网络来源时必需；按 SRC-ID 显式给出 v3 未保存的"
            "完整历史跳转链"
        ),
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        outcome = run_v3_to_v4(
            ROOT,
            evidence_map_path=args.evidence_map,
            redirect_chain_map_path=args.redirect_chain_map,
            validate_target=lambda: collect_validation_errors(
                check_report=False,
                profile="remote",
            ),
            finalize=write_status_report,
        )
        if outcome == "already_v4":
            print("数据已经是 schema v4，无需迁移。")
            return 0
        if outcome == "already_complete":
            print("v3→v4 迁移此前已完成；状态报告已刷新。")
            return 0
        action = "完成" if outcome == "prepared_and_applied" else "续跑完成"
        print(f"v3→v4 迁移{action}，数据与状态报告均已校验。")
        return 0
    except HarnessError as exc:
        print(f"错误：{exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
