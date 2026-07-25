from __future__ import annotations

import argparse
import sys
from typing import Any, Protocol

from .commands.programs import (
    command_program_add,
    command_program_list,
    command_program_retire,
    command_program_show,
    command_program_update,
)
from .commands.project import (
    command_check,
    command_doctor,
    command_git_readiness,
    command_note_new,
    command_public_projection_check,
    command_public_projection_sync,
    command_report,
    command_status,
)
from .commands.sources import (
    command_source_add,
    command_source_attach,
    command_source_audit,
    command_source_capture,
    command_source_list,
    command_source_mark,
    command_source_show,
    command_source_verify,
)
from .commands.study import command_study_log
from .commands.tasks import (
    command_task_add,
    command_task_block,
    command_task_criterion_pass,
    command_task_criterion_reset,
    command_task_done,
    command_task_list,
    command_task_reopen,
    command_task_resume,
    command_task_show,
    command_task_start,
)
from .core import PRIORITY_ORDER, SOURCE_KINDS, HarnessError


class SubparserCollection(Protocol):
    def add_parser(
        self, name: str, **kwargs: Any
    ) -> argparse.ArgumentParser: ...


def add_project_commands(subparsers: SubparserCollection) -> None:
    doctor = subparsers.add_parser("doctor", help="检查会话启动基线")
    doctor.set_defaults(func=command_doctor)
    status = subparsers.add_parser("status", help="显示项目总览")
    status.set_defaults(func=command_status)
    report = subparsers.add_parser("report", help="生成结构化状态报告")
    report.set_defaults(func=command_report)
    git_readiness = subparsers.add_parser(
        "git-readiness",
        help="验证仓库存在可恢复提交基线且未忽略文件均已进入 HEAD",
    )
    git_readiness.set_defaults(func=command_git_readiness)
    note_new = subparsers.add_parser("note-new", help="从模板创建笔记")
    note_new.add_argument(
        "--template",
        choices=("daily-note", "research-note", "source-note", "weekly-review"),
        required=True,
        help="模板名称",
    )
    note_new.add_argument("--title", required=True, help="笔记标题")
    note_new.add_argument("--date", help="日期，默认为今天")
    note_new.set_defaults(func=command_note_new)
    check = subparsers.add_parser("check", help="验证数据、引用和生成文件")
    check.add_argument(
        "--profile",
        choices=("local", "remote"),
        default="local",
        help=(
            "local 验证仓库外文件 bytes；"
            "remote 仅验证仓库外引用元数据"
        ),
    )
    check.set_defaults(func=command_check)
    public_projection_check = subparsers.add_parser(
        "public-projection-check",
        help="只读验证公开 engine 单向投影与临时质量门禁",
    )
    public_projection_check.set_defaults(
        func=command_public_projection_check
    )
    public_projection_sync = subparsers.add_parser(
        "public-projection-sync",
        help="预检通过后将私有 tracked engine 同步到公开 fixture",
    )
    public_projection_sync.set_defaults(
        func=command_public_projection_sync
    )


def add_task_commands(subparsers: SubparserCollection) -> None:
    task_add = subparsers.add_parser("task-add", help="创建带验收条件的任务")
    task_add.add_argument("--title", required=True, help="任务标题")
    task_add.add_argument("--category", required=True, help="任务类别")
    task_add.add_argument("--due", help="截止日期，YYYY-MM-DD")
    task_add.add_argument(
        "--priority",
        choices=tuple(PRIORITY_ORDER),
        default="medium",
        help="优先级",
    )
    task_add.add_argument(
        "--acceptance",
        action="append",
        required=True,
        help="验收条件，可重复传入",
    )
    task_add.add_argument(
        "--blocked-by",
        action="append",
        help="前置任务 ID，可重复传入",
    )
    task_add.set_defaults(func=command_task_add)

    task_list = subparsers.add_parser("task-list", help="列出任务")
    task_list.add_argument("--all", action="store_true", help="同时显示已完成任务")
    task_list.set_defaults(func=command_task_list)
    task_show = subparsers.add_parser("task-show", help="显示任务验收与证据详情")
    task_show.add_argument("id", help="任务 ID")
    task_show.set_defaults(func=command_task_show)
    task_start = subparsers.add_parser("task-start", help="开始一个可执行任务")
    task_start.add_argument("id", help="任务 ID")
    task_start.set_defaults(func=command_task_start)
    task_block = subparsers.add_parser("task-block", help="记录任务阻塞")
    task_block.add_argument("id", help="任务 ID")
    task_block.add_argument("--reason", required=True, help="具体阻塞原因")
    task_block.set_defaults(func=command_task_block)
    task_resume = subparsers.add_parser(
        "task-resume",
        help="恢复阻塞任务并保留本轮验收证据",
    )
    task_resume.add_argument("id", help="任务 ID")
    task_resume.set_defaults(func=command_task_resume)
    task_reopen = subparsers.add_parser(
        "task-reopen",
        help="重开已完成任务并清空旧验收证据",
    )
    task_reopen.add_argument("id", help="任务 ID")
    task_reopen.set_defaults(func=command_task_reopen)
    task_criterion_pass = subparsers.add_parser(
        "task-criterion-pass",
        help="用证据通过一条任务验收条件",
    )
    task_criterion_pass.add_argument("id", help="任务 ID")
    task_criterion_pass.add_argument("criterion", help="验收条件 ID，例如 AC-01")
    task_criterion_pass.add_argument(
        "--evidence",
        action="append",
        required=True,
        help="verified 来源编号或仓库相对文件路径，可重复传入",
    )
    task_criterion_pass.set_defaults(func=command_task_criterion_pass)
    task_criterion_reset = subparsers.add_parser(
        "task-criterion-reset",
        help="重置一条已通过的任务验收条件",
    )
    task_criterion_reset.add_argument("id", help="任务 ID")
    task_criterion_reset.add_argument(
        "criterion", help="验收条件 ID，例如 AC-01"
    )
    task_criterion_reset.set_defaults(func=command_task_criterion_reset)
    task_done = subparsers.add_parser(
        "task-done", help="关闭所有验收项已通过的任务"
    )
    task_done.add_argument("id", help="任务 ID")
    task_done.set_defaults(func=command_task_done)


def add_source_commands(subparsers: SubparserCollection) -> None:
    source_add = subparsers.add_parser("source-add", help="登记调研来源")
    source_add.add_argument("--title", required=True, help="来源标题")
    source_add.add_argument("--publisher", required=True, help="发布主体")
    source_add.add_argument(
        "--kind",
        choices=tuple(sorted(SOURCE_KINDS)),
        required=True,
        help="来源类型",
    )
    source_add.add_argument("--url", help="原始页面 URL")
    source_add.add_argument("--local-path", help="本地文件的项目相对路径")
    source_add.add_argument("--published", help="发布日期，YYYY-MM-DD")
    source_add.add_argument("--year", type=int, help="适用适用年份")
    source_add.add_argument("--checked", help="登记日期，默认为今天")
    source_add.add_argument("--claim", required=True, help="该来源支持的结论")
    source_add.set_defaults(func=command_source_add)
    source_list = subparsers.add_parser("source-list", help="列出来源")
    source_list.add_argument("--all", action="store_true", help="包含已淘汰来源")
    source_list.set_defaults(func=command_source_list)
    source_show = subparsers.add_parser("source-show", help="显示来源取证详情")
    source_show.add_argument("id", help="来源 ID")
    source_show.set_defaults(func=command_source_show)
    source_capture = subparsers.add_parser(
        "source-capture",
        help="抓取已登记 URL 并保存不可变快照",
    )
    source_capture.add_argument("id", help="来源 ID")
    source_capture.set_defaults(func=command_source_capture)
    source_attach = subparsers.add_parser(
        "source-attach",
        help="为来源附加 snapshots/ 下的人工快照",
    )
    source_attach.add_argument("id", help="来源 ID")
    source_attach.add_argument(
        "--snapshot",
        required=True,
        help="snapshots/ 下以 YYYY-MM-DD_ 开头的文件",
    )
    source_attach.add_argument(
        "--observed-url",
        action="append",
        required=True,
        help=(
            "人工取证观察到的完整 URL 链，按请求顺序重复传入；"
            "首项必须是原始 URL，无重定向时只传一次"
        ),
    )
    source_attach.set_defaults(func=command_source_attach)
    source_verify = subparsers.add_parser("source-verify", help="核验已有来源")
    source_verify.add_argument("id", help="来源 ID")
    source_verify.add_argument("--publisher", required=True, help="确认后的发布主体")
    source_verify.add_argument("--year", type=int, required=True, help="适用适用年份")
    source_verify.add_argument("--published", help="发布日期，YYYY-MM-DD")
    source_verify.add_argument(
        "--publication-note",
        help="无法确定发布日期时的原因说明",
    )
    source_verify.add_argument(
        "--claim",
        required=True,
        help="人工核验后确认的、具体可追溯结论",
    )
    source_verify.set_defaults(func=command_source_verify)
    source_mark = subparsers.add_parser(
        "source-mark",
        help="将来源标记为冲突或已被替代，并记录原因",
    )
    source_mark.add_argument("id", help="来源 ID")
    source_mark.add_argument(
        "--status",
        choices=("conflict", "superseded"),
        required=True,
        help="目标状态",
    )
    source_mark.add_argument("--reason", required=True, help="状态变更原因")
    source_mark.set_defaults(func=command_source_mark)
    source_audit = subparsers.add_parser("source-audit", help="审计来源完整性和时效")
    source_audit.set_defaults(func=command_source_audit)


def add_study_and_program_commands(
    subparsers: SubparserCollection,
) -> None:
    study_log = subparsers.add_parser("study-log", help="记录一次学习")
    study_log.add_argument("--subject", required=True, help="项目")
    study_log.add_argument("--minutes", type=int, required=True, help="学习分钟数")
    study_log.add_argument("--topic", required=True, help="主题")
    study_log.add_argument("--note", help="补充说明")
    study_log.add_argument("--date", help="日期，默认为今天")
    study_log.set_defaults(func=command_study_log)
    def add_program_fields(program_parser: argparse.ArgumentParser) -> None:
        program_parser.add_argument("--code", required=True, help="实体代码")
        program_parser.add_argument("--name", required=True, help="实体名称")
        program_parser.add_argument(
            "--institution",
            required=True,
            help="培养单位",
        )
        program_parser.add_argument(
            "--direction",
            action="append",
            required=True,
            help="研究方向，可重复传入",
        )
        program_parser.add_argument(
            "--subject",
            action="append",
            required=True,
            help="完整阶段一项目，格式为 项目代码=项目名称，可重复传入",
        )
        program_parser.add_argument(
            "--year",
            type=int,
            required=True,
            help="适用适用年份",
        )
        program_parser.add_argument(
            "--evidence",
            action="append",
            required=True,
            help=(
                "字段级出处，格式为 "
                "identity|research_directions|exam_subjects|"
                "verification_status=SRC-ID@来源定位；"
                "每类至少一条，可重复传入"
            ),
        )

    program_add = subparsers.add_parser(
        "program-add",
        help="依据已核验官方来源录入目标实体",
    )
    add_program_fields(program_add)
    program_add.set_defaults(func=command_program_add)
    program_update = subparsers.add_parser(
        "program-update",
        help="用最新已核验官方来源原子更新既有实体",
    )
    add_program_fields(program_update)
    program_update.set_defaults(func=command_program_update)
    program_retire = subparsers.add_parser(
        "program-retire",
        help="依据同年度已核验官方来源撤销既有实体",
    )
    program_retire.add_argument("code", help="实体代码")
    program_retire.add_argument(
        "--year",
        type=int,
        required=True,
        help="适用适用年份",
    )
    program_retire.add_argument(
        "--evidence",
        action="append",
        required=True,
        help=(
            "证明目录变更的字段级出处，格式为 SRC-ID@来源定位，"
            "可重复传入"
        ),
    )
    program_retire.add_argument(
        "--reason",
        required=True,
        help="官方目录撤销或移除该实体的具体说明",
    )
    program_retire.set_defaults(func=command_program_retire)
    program_list = subparsers.add_parser("program-list", help="列出目标实体")
    program_list.add_argument("--year", type=int, help="按适用年份筛选")
    program_list.set_defaults(func=command_program_list)
    program_show = subparsers.add_parser(
        "program-show",
        help="显示实体、完整阶段一项目与来源详情",
    )
    program_show.add_argument("code", help="实体代码")
    program_show.add_argument("--year", type=int, help="适用年份")
    program_show.set_defaults(func=command_program_show)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="样例记录项目结构化研究调研与资料整理 harness"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    add_project_commands(subparsers)
    add_task_commands(subparsers)
    add_source_commands(subparsers)
    add_study_and_program_commands(subparsers)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        args.func(args)
    except HarnessError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    return 0
