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
from .commands.study import (
    command_learning_review_add,
    command_recall_add,
    command_retest_record,
    command_study_attempt_add,
    command_study_log,
    command_study_run_add,
    command_study_run_freeze,
    command_study_status,
)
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
from .core import (
    PRIORITY_ORDER,
    SOURCE_KINDS,
    HarnessError,
    admission_monitoring_enabled,
)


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
        help="verified 来源编号或仓库相对文件路径，可重复传入",
    )
    task_criterion_pass.add_argument(
        "--record-evidence",
        action="append",
        help="已冻结作答、已完成复测或闭卷回忆记录 ID，可重复传入",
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
    source_add.add_argument(
        "--local-path",
        help="仅 local 来源可用的本地文件项目相对路径",
    )
    source_add.add_argument("--published", help="发布日期，YYYY-MM-DD")
    source_add.add_argument(
        "--year",
        type=int,
        help="适用招生年份，最多为当前目标招生年 + 1",
    )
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
    source_verify.add_argument(
        "--year",
        type=int,
        required=True,
        help="适用招生年份，最多为当前目标招生年 + 1",
    )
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


def add_admission_commands(subparsers: SubparserCollection) -> None:
    if not admission_monitoring_enabled():
        return
    from .commands.admissions import (
        command_admission_catalog_diff,
        command_admission_monitor_year_rollover,
        command_admission_monitor_record,
        command_admission_monitor_status,
        command_admission_year_rollover,
        command_program_catalog_apply,
        command_program_year_rollover,
    )

    monitor_status = subparsers.add_parser(
        "admission-monitor-status",
        help="显示年度正式招生材料监测、到期与批准状态",
    )
    monitor_status.add_argument(
        "--as-of",
        help="证据日期 YYYY-MM-DD，默认为今天",
    )
    monitor_status.set_defaults(func=command_admission_monitor_status)

    monitor_rollover = subparsers.add_parser(
        "admission-monitor-year-rollover",
        help="分步恢复：校验候选 JSON 并原子转入 config 年度 monitor",
    )
    monitor_rollover.add_argument(
        "--to-year",
        type=int,
        required=True,
        help="必须与 config exam_cycle.admission_year 一致",
    )
    monitor_rollover.add_argument(
        "--candidate",
        required=True,
        help="仓库内已完整记录新年度首批检查的 JSON 文件",
    )
    monitor_rollover.set_defaults(
        func=command_admission_monitor_year_rollover
    )

    annual_rollover = subparsers.add_parser(
        "admission-year-rollover",
        help="事务性同步轮转 config、monitor 归档与专业投影",
    )
    annual_rollover.add_argument(
        "--to-year",
        type=int,
        required=True,
        help="只能是当前 config 目标年度的下一年",
    )
    annual_rollover.add_argument(
        "--candidate",
        required=True,
        help="仓库内已完整记录新年度首批检查的 monitor JSON",
    )
    annual_rollover.set_defaults(func=command_admission_year_rollover)

    monitor_record = subparsers.add_parser(
        "admission-monitor-record",
        help="向正式招生材料 monitor 追加不可变核验事件",
    )
    monitor_record.add_argument("monitor_id", help="AMON-ID")
    monitor_record.add_argument("--checked-on", required=True, help="核验日期")
    monitor_record.add_argument(
        "--outcome",
        choices=(
            "not_published",
            "unchanged",
            "published",
            "changed",
            "withdrawn",
            "conflict",
        ),
        required=True,
        help="核验结果",
    )
    monitor_record.add_argument(
        "--observed-source",
        action="append",
        required=True,
        help="本次新抓取并核验的官方 SRC-ID，可重复传入",
    )
    monitor_record.add_argument(
        "--material-source",
        help=(
            "published/changed 以及 program_catalog unchanged 对应的"
            "目标年度正式材料 SRC-ID"
        ),
    )
    monitor_record.add_argument(
        "--semantic-fingerprint",
        required=True,
        help=(
            "64 位小写十六进制指纹；目录为规范化语义指纹，"
            "其他材料为观察快照 SHA-256 排序多重集指纹"
        ),
    )
    monitor_record.add_argument(
        "--next-check-on",
        required=True,
        help="独立确定的下次核验日期 YYYY-MM-DD",
    )
    monitor_record.add_argument("--note", required=True, help="结论与边界说明")
    monitor_record.set_defaults(func=command_admission_monitor_record)

    catalog_diff = subparsers.add_parser(
        "admission-catalog-diff",
        help="解析两个官方目录快照并输出七类确定性字段差分 JSON",
    )
    catalog_diff.add_argument(
        "--before-source",
        required=True,
        help="基线正式目录 SRC-ID",
    )
    catalog_diff.add_argument(
        "--after-source",
        required=True,
        help="候选正式目录 SRC-ID",
    )
    catalog_diff.set_defaults(func=command_admission_catalog_diff)

    catalog_apply = subparsers.add_parser(
        "program-catalog-apply",
        help="从 monitor 批准的目标年度正式目录原子生成专业记录",
    )
    catalog_apply.add_argument(
        "--reinstate",
        action="append",
        default=[],
        help="明确允许从 withdrawn 恢复的专业代码，可重复传入",
    )
    catalog_apply.add_argument(
        "--retire",
        action="append",
        default=[],
        help="明确确认目录移除，格式 CODE=撤销原因，可重复传入",
    )
    catalog_apply.set_defaults(func=command_program_catalog_apply)

    year_rollover = subparsers.add_parser(
        "program-year-rollover",
        help="分步恢复：将专业投影原子转入 config 年度",
    )
    year_rollover.add_argument(
        "--to-year",
        type=int,
        required=True,
        help="必须与 config exam_cycle.admission_year 一致",
    )
    year_rollover.set_defaults(func=command_program_year_rollover)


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

    study_run_add = subparsers.add_parser(
        "study-run-add",
        help="创建一组待录入并最终冻结的作答运行",
    )
    study_run_add.add_argument("--subject-code", required=True, help="科目代码")
    study_run_add.add_argument("--material-id", required=True, help="已登记材料 SRC-ID")
    study_run_add.add_argument(
        "--run-kind",
        choices=("diagnostic", "full_paper", "practice"),
        required=True,
        help="运行类型",
    )
    study_run_add.add_argument("--started-at", required=True, help="ISO 8601 开始时间")
    study_run_add.add_argument("--ended-at", required=True, help="ISO 8601 结束时间")
    study_run_add.add_argument(
        "--planned-seconds",
        type=int,
        required=True,
        help="计划时长（秒）",
    )
    study_run_add.add_argument(
        "--continuous",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="是否为连续运行",
    )
    study_run_add.add_argument(
        "--resource-mode",
        choices=("closed_book", "open_book", "mixed"),
        required=True,
        help="整组资源模式",
    )
    study_run_add.add_argument(
        "--prior-exposure",
        choices=("none", "partial", "full", "unknown"),
        required=True,
        help="运行前答案或既有书写暴露",
    )
    study_run_add.add_argument("--exposure-note", help="暴露说明")
    study_run_add.add_argument(
        "--required-question",
        action="append",
        required=True,
        help="必答稳定题号，可重复传入",
    )
    study_run_add.add_argument(
        "--choice-question",
        action="append",
        help="同一选答组候选题号，可重复传入",
    )
    study_run_add.add_argument(
        "--chosen-question",
        help="本次实际选择的一个选答题号",
    )
    study_run_add.set_defaults(func=command_study_run_add)

    study_attempt_add = subparsers.add_parser(
        "study-attempt-add",
        help="向尚未冻结的运行追加一次逐题作答",
    )
    study_attempt_add.add_argument("run_id", help="RUN-ID")
    study_attempt_add.add_argument("--question-id", required=True, help="稳定题号")
    study_attempt_add.add_argument(
        "--attempt-kind",
        choices=("initial", "practice", "open_book_correction"),
        required=True,
        help="作答类型",
    )
    study_attempt_add.add_argument("--started-at", required=True, help="ISO 8601 开始时间")
    study_attempt_add.add_argument("--ended-at", required=True, help="ISO 8601 结束时间")
    study_attempt_add.add_argument("--paused-seconds", type=int, default=0, help="中断秒数")
    study_attempt_add.add_argument("--net-seconds", type=int, required=True, help="净用时秒数")
    study_attempt_add.add_argument(
        "--resource-mode",
        choices=("closed_book", "open_book", "mixed"),
        required=True,
        help="本题资源模式",
    )
    study_attempt_add.add_argument(
        "--answer-exposure",
        choices=("none", "prior", "during", "unknown"),
        required=True,
        help="本题答案/提示暴露",
    )
    study_attempt_add.add_argument("--exposure-note", help="暴露说明")
    study_attempt_add.add_argument(
        "--level",
        choices=("L0", "L1", "L2", "L3", "L4"),
        required=True,
        help="自评完成度",
    )
    study_attempt_add.add_argument(
        "--primary-error",
        choices=("K", "C", "M", "A", "P", "T"),
        help="L0—L3 首因",
    )
    study_attempt_add.add_argument(
        "--secondary-error",
        choices=("K", "C", "M", "A", "P", "T"),
        help="可选次因",
    )
    study_attempt_add.add_argument("--breakpoint", help="最早关键断点")
    study_attempt_add.add_argument("--next-action", required=True, help="下一步最小动作")
    study_attempt_add.add_argument(
        "--atom-evidence",
        action="append",
        required=True,
        help="ATOM-ID@本次实际覆盖范围，可重复传入",
    )
    study_attempt_add.set_defaults(func=command_study_attempt_add)

    study_run_freeze = subparsers.add_parser(
        "study-run-freeze",
        help="校验固定分母并自动冻结 D+1/D+3/D+7 周期",
    )
    study_run_freeze.add_argument("run_id", help="RUN-ID")
    study_run_freeze.add_argument(
        "--backfill-reason",
        help="非 D0 当日录入时必填的回填原因",
    )
    study_run_freeze.set_defaults(func=command_study_run_freeze)

    retest_record = subparsers.add_parser(
        "retest-record",
        help="追加到期复测 completed 或 missing 结果",
    )
    retest_record.add_argument("cycle_id", help="CYC-ID")
    retest_record.add_argument(
        "--stage",
        choices=("D+1", "D+3", "D+7"),
        required=True,
        help="冻结阶段",
    )
    retest_record.add_argument(
        "--outcome",
        choices=("completed", "missing"),
        required=True,
        help="结果类型",
    )
    retest_record.add_argument("--started-at", help="completed 的 ISO 8601 开始时间")
    retest_record.add_argument("--ended-at", help="completed 的 ISO 8601 结束时间")
    retest_record.add_argument("--paused-seconds", type=int, help="中断秒数")
    retest_record.add_argument("--net-seconds", type=int, help="净用时秒数")
    retest_record.add_argument(
        "--resource-mode",
        choices=("closed_book", "open_book", "mixed"),
        help="completed 的资源模式",
    )
    retest_record.add_argument(
        "--answer-exposure",
        choices=("none", "prior", "during", "unknown"),
        help="completed 的答案/提示暴露",
    )
    retest_record.add_argument("--exposure-note", help="暴露说明")
    retest_record.add_argument(
        "--level",
        choices=("L0", "L1", "L2", "L3", "L4"),
        help="completed 的 L 等级",
    )
    retest_record.add_argument(
        "--primary-error",
        choices=("K", "C", "M", "A", "P", "T"),
        help="L0—L3 首因",
    )
    retest_record.add_argument(
        "--secondary-error",
        choices=("K", "C", "M", "A", "P", "T"),
        help="可选次因",
    )
    retest_record.add_argument("--breakpoint", help="最早关键断点")
    retest_record.add_argument("--next-action", help="下一步最小动作")
    retest_record.add_argument(
        "--atom-evidence",
        action="append",
        help="ATOM-ID@本次实际覆盖范围，可重复传入",
    )
    retest_record.set_defaults(func=command_retest_record)

    recall_add = subparsers.add_parser(
        "recall-add",
        help="记录可派生 R 状态的定义/定理条件闭卷回忆",
    )
    recall_add.add_argument("--subject-code", required=True, help="科目代码")
    recall_add.add_argument("--material-id", required=True, help="已登记材料 SRC-ID")
    recall_add.add_argument("--prompt-id", required=True, help="稳定回忆提示 ID")
    recall_add.add_argument("--date", help="日期，默认为今天")
    recall_add.add_argument(
        "--resource-mode",
        choices=("closed_book", "open_book", "mixed"),
        required=True,
        help="资源模式",
    )
    recall_add.add_argument(
        "--answer-exposure",
        choices=("none", "prior", "during", "unknown"),
        required=True,
        help="答案/提示暴露",
    )
    recall_add.add_argument("--exposure-note", help="暴露说明")
    recall_add.add_argument(
        "--result",
        choices=("complete", "partial"),
        required=True,
        help="是否完整写出主要定义、对象和条件",
    )
    recall_add.add_argument(
        "--atom-evidence",
        action="append",
        required=True,
        help="ATOM-ID@本次实际覆盖范围，可重复传入",
    )
    recall_add.add_argument("--next-action", required=True, help="下一步最小动作")
    recall_add.set_defaults(func=command_recall_add)

    learning_review_add = subparsers.add_parser(
        "learning-review-add",
        help="为 ATT 或 completed RET 追加不可变交叉核验事件",
    )
    learning_review_add.add_argument("target_record_id", help="ATT-ID 或 completed RET-ID")
    learning_review_add.add_argument(
        "--status",
        choices=("corroborated", "contradicted"),
        required=True,
        help="核验结论",
    )
    learning_review_add.add_argument(
        "--method",
        choices=("independent_rework", "reference", "official"),
        required=True,
        help="核验方法",
    )
    learning_review_add.add_argument("--source-id", help="reference/official 所用 SRC-ID")
    learning_review_add.add_argument("--reviewed-at", required=True, help="ISO 8601 核验时间")
    learning_review_add.add_argument("--note", required=True, help="核验结论和边界")
    learning_review_add.set_defaults(func=command_learning_review_add)

    study_status = subparsers.add_parser(
        "study-status",
        help="按显式日期显示 N/R/E/S、复测与错因原始计数",
    )
    study_status.add_argument("--subject-code", help="只显示一个科目代码")
    study_status.add_argument("--as-of", help="YYYY-MM-DD，默认为今天")
    study_status.set_defaults(func=command_study_status)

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
            help="适用招生年份",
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
        help="适用招生年份",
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
    add_admission_commands(subparsers)
    add_study_and_program_commands(subparsers)
    return parser


def main() -> int:
    try:
        args = build_parser().parse_args()
        args.func(args)
    except HarnessError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    return 0
