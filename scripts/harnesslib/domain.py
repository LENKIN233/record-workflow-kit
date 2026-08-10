from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .core import (
    ADMISSION_MONITORING_PATH,
    LEARNING_EVIDENCE_ID_PATTERNS,
    LEARNING_RECORDS_PATH,
    PRIORITY_ORDER,
    PROGRAMS_PATH,
    ROOT,
    SOURCE_ID_PATTERN,
    SOURCES_PATH,
    SOURCE_STATUSES,
    STATUS_REPORT_PATH,
    STUDY_LOGS_PATH,
    SYLLABUS_ATOMS_PATH,
    TASKS_PATH,
    TASK_STATUSES,
    HarnessError,
    admission_monitoring_enabled,
    atomic_write_text,
    load_json,
    load_jsonl,
    markdown_cell,
    parse_date,
    project_config,
    research_categories,
    relative,
    resolve_data_path,
    sha256_file,
    timezone as project_timezone,
    today,
)
from .learning import derive_learning_report


def _derive_monitor_status(
    data: Any,
    as_of: date,
) -> dict[str, dict[str, Any]]:
    from .validators.admissions import derive_monitor_status

    return derive_monitor_status(data, as_of)


def _annual_material_status(data: Any, as_of: date) -> str:
    from .validators.admissions import annual_material_status

    return annual_material_status(data, as_of)


def unresolved_blockers(
    task: dict[str, Any], task_map: dict[str, dict[str, Any]]
) -> list[str]:
    return [
        blocker
        for blocker in task.get("blocked_by", [])
        if blocker not in task_map or task_map[blocker].get("status") != "done"
    ]


def actionable_tasks(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    task_map = {task.get("id"): task for task in tasks}
    return [
        task
        for task in tasks
        if task.get("status") in {"pending", "in_progress"}
        and not unresolved_blockers(task, task_map)
    ]


def sorted_tasks(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    status_order = {"in_progress": 0, "pending": 1, "blocked": 2, "done": 3}
    return sorted(
        tasks,
        key=lambda task: (
            status_order.get(task.get("status"), 99),
            PRIORITY_ORDER.get(task.get("priority"), 99),
            task.get("due") or "9999-12-31",
            task.get("id") or "",
        ),
    )


def evidence_error(
    evidence: Any,
    source_map: dict[str, dict[str, Any]],
    *,
    require_verified_source: bool,
) -> str | None:
    if not isinstance(evidence, str) or not evidence.strip():
        return "证据必须是非空字符串"
    if SOURCE_ID_PATTERN.fullmatch(evidence):
        source = source_map.get(evidence)
        if source is None:
            return f"来源证据不存在：{evidence}"
        if require_verified_source and source.get("status") not in {
            "verified",
            "superseded",
        }:
            return f"来源证据尚未进入可信状态：{evidence}"
        return None
    try:
        path = resolve_data_path(evidence)
    except HarnessError as exc:
        return str(exc)
    if not path.is_relative_to(ROOT.resolve()):
        return f"完成证据必须位于仓库内：{evidence}"
    if not path.is_file():
        return f"文件证据不存在：{evidence}"
    return None


def record_evidence_error(
    evidence: Any,
    learning_record_map: dict[str, dict[str, Any]],
) -> str | None:
    """Validate a task reference to an earned learning record.

    Record evidence deliberately has its own namespace.  It must never fall
    through to path resolution, and container records such as runs/cycles do
    not count as evidence that work was performed.
    """
    if not isinstance(evidence, str) or not evidence.strip():
        return "学习记录证据必须是非空字符串"
    if not any(pattern.fullmatch(evidence) for pattern in LEARNING_EVIDENCE_ID_PATTERNS):
        return f"学习记录证据 ID 格式无效：{evidence}"
    record = learning_record_map.get(evidence)
    if record is None:
        return f"学习记录证据不存在：{evidence}"
    record_type = record.get("record_type")
    if record_type == "attempt":
        run = learning_record_map.get(record.get("run_id"))
        if not isinstance(run, dict) or run.get("status") != "frozen":
            return f"作答记录尚未随运行冻结：{evidence}"
    elif record_type == "retest":
        if record.get("outcome") != "completed":
            return f"missing 复测不能作为完成证据：{evidence}"
    elif record_type == "recall":
        if record.get("result") != "complete":
            return f"未完成回忆记录不能作为完成证据：{evidence}"
    else:
        return f"记录类型不能作为任务证据：{evidence}"
    return None


def evidence_policy_errors(
    task: dict[str, Any],
    evidence: list[str],
    source_map: dict[str, dict[str, Any]],
) -> list[str]:
    category = task.get("category")
    if not isinstance(category, str) or category not in research_categories():
        return []
    official_sources = [
        item
        for item in evidence
        if isinstance(item, str)
        and SOURCE_ID_PATTERN.fullmatch(item)
        and item in source_map
        and source_map[item].get("kind") == "official"
        and source_map[item].get("status") in {"verified", "superseded"}
    ]
    expected_directory = (ROOT / "research" / category).resolve()
    research_files = []
    for item in evidence:
        if not isinstance(item, str):
            continue
        if SOURCE_ID_PATTERN.fullmatch(item):
            continue
        try:
            path = resolve_data_path(item)
        except HarnessError:
            continue
        if (
            path.is_file()
            and path.is_relative_to(expected_directory)
            and not path.name.startswith(".")
            and path.suffix.lower() in {".md", ".json", ".csv", ".tsv", ".pdf"}
        ):
            research_files.append(item)
    errors = []
    if not official_sources:
        errors.append("研究任务至少需要一个 verified 官方来源证据")
    if not research_files:
        errors.append(
            f"研究任务至少需要一个 research/{category}/ 下的文件证据"
        )
    return errors


def criterion_evidence(task: dict[str, Any]) -> list[str]:
    evidence: list[str] = []
    for criterion in task.get("acceptance_criteria", []):
        if isinstance(criterion, dict):
            criterion_items = criterion.get("evidence")
            if isinstance(criterion_items, list):
                evidence.extend(
                    item for item in criterion_items if isinstance(item, str)
                )
    return list(dict.fromkeys(evidence))


def criterion_record_evidence(task: dict[str, Any]) -> list[str]:
    evidence: list[str] = []
    for criterion in task.get("acceptance_criteria", []):
        if isinstance(criterion, dict):
            criterion_items = criterion.get("record_evidence")
            if isinstance(criterion_items, list):
                evidence.extend(
                    item for item in criterion_items if isinstance(item, str)
                )
    return list(dict.fromkeys(evidence))


def criterion_progress(task: dict[str, Any]) -> str:
    criteria = [
        criterion
        for criterion in task.get("acceptance_criteria", [])
        if isinstance(criterion, dict)
    ]
    passed = sum(
        criterion.get("status") == "passed" for criterion in criteria
    )
    return f"{passed}/{len(criteria)}"


def weekly_minutes(logs: list[dict[str, Any]], as_of: date) -> int:
    monday = as_of - timedelta(days=as_of.weekday())
    return sum(
        int(log.get("minutes", 0))
        for log in logs
        if log.get("date") and monday <= parse_date(log["date"], "date") <= as_of
    )


def _raw_ratio(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "N/A (0/0)"
    return f"{numerator}/{denominator}"


def render_learning_status(
    *,
    as_of: date,
    subject_code: str | None = None,
    learning_records: list[dict[str, Any]] | None = None,
    syllabus_atoms: list[dict[str, Any]] | None = None,
) -> str:
    """Render deterministic process evidence from an explicit date boundary."""
    records = (
        learning_records
        if learning_records is not None
        else load_jsonl(LEARNING_RECORDS_PATH)
    )
    atoms = (
        syllabus_atoms
        if syllabus_atoms is not None
        else load_jsonl(SYLLABUS_ATOMS_PATH)
    )
    report = derive_learning_report(
        records,
        atoms,
        as_of,
        report_timezone=project_timezone(),
    )
    atom_subjects = report["atom_states"]["by_subject"]
    subjects = [
        subject
        for subject in atom_subjects
        if subject_code is None or subject == subject_code
    ]
    if subject_code is not None and not subjects:
        raise HarnessError(f"考纲台账中不存在科目代码：{subject_code}")

    lines = [
        "## 结构化学习证据",
        "",
        f"- 证据日期：{as_of.isoformat()}",
        "- 以下均为仓库过程记录的原始计数，只用于安排学习动作。",
        "",
        "### 考纲原子状态",
        "",
        "| 科目 | 固定原子数 | N | R | E | S | 校验 |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for subject in subjects:
        counts = atom_subjects[subject]
        total = int(counts["total"])
        state_total = sum(int(counts[state]) for state in ("N", "R", "E", "S"))
        lines.append(
            f"| {markdown_cell(subject)} | {total} | {counts['N']} | "
            f"{counts['R']} | {counts['E']} | {counts['S']} | "
            f"{state_total}/{total} |"
        )
    if not subjects:
        lines.append("| - | 0 | 0 | 0 | 0 | 0 | 0/0 |")

    lines.extend(
        [
            "",
            "### 冻结复测义务",
            "",
            (
                "| 科目 | 阶段 | 已到期 | 按期完成 | 到期未按时完成 | "
                "迟做补回 | 逾期未补 | 今日待完成 |"
            ),
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    retests = report["retests"]["by_subject_stage"]
    for subject in subjects:
        for stage in ("D+1", "D+3", "D+7"):
            counts = retests[subject][stage]
            due = int(counts["due"])
            missing = int(counts["missing"])
            lines.append(
                f"| {markdown_cell(subject)} | {stage} | {due} | "
                f"{_raw_ratio(int(counts['on_time']), due)} | "
                f"{_raw_ratio(missing, due)} | "
                f"{_raw_ratio(int(counts['late']), missing)} | "
                f"{_raw_ratio(int(counts['overdue']), missing)} | "
                f"{_raw_ratio(int(counts['today']), due)} |"
            )
    if not subjects:
        lines.append(
            "| - | - | 0 | N/A (0/0) | N/A (0/0) | "
            "N/A (0/0) | N/A (0/0) | N/A (0/0) |"
        )

    lines.extend(
        [
            "",
            "### 错因组合",
            "",
            "| 科目 | 首因/次因 | 原始计数 | 记录 ID |",
            "|---|---|---:|---|",
        ]
    )
    error_pairs = report["error_pairs"]
    for subject in subjects:
        denominator = int(error_pairs[subject]["denominator"])
        pairs = error_pairs[subject]["pairs"]
        if not pairs:
            lines.append(
                f"| {markdown_cell(subject)} | - | N/A (0/0) | - |"
            )
            continue
        for pair in pairs:
            secondary = pair["secondary"] or "—"
            lines.append(
                f"| {markdown_cell(subject)} | "
                f"{pair['primary']}/{secondary} | "
                f"{_raw_ratio(int(pair['count']), denominator)} | "
                f"{markdown_cell('、'.join(pair['record_ids']))} |"
            )
    lines.append("")
    return "\n".join(lines)


def render_admission_monitoring_status(
    *,
    as_of: date,
    monitoring_data: dict[str, Any] | None = None,
) -> str:
    """Render explicit annual-material schedules and effective outcomes."""

    if not admission_monitoring_enabled():
        return ""
    monitoring = (
        monitoring_data
        if monitoring_data is not None
        else load_json(ADMISSION_MONITORING_PATH)
    )
    statuses = _derive_monitor_status(monitoring, as_of)
    monitor_map = {
        monitor.get("id"): monitor
        for monitor in monitoring.get("monitors", [])
        if isinstance(monitor, dict)
    }
    lines = [
        "## 正式招生材料监测",
        "",
        f"- 年度材料门：`{_annual_material_status(monitoring, as_of)}`",
        "- 下次日期来自各材料发布窗口，不使用统一来源过期阈值代替。",
        "",
        "| Monitor | 材料 | 最新结果 | 有效结果 | 核验日 | 下次 | 调度 | 批准来源 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for monitor_id, status in statuses.items():
        monitor = monitor_map.get(monitor_id, {})
        lines.append(
            "| "
            + " | ".join(
                markdown_cell(value)
                for value in (
                    monitor_id,
                    monitor.get("title") or status.get("material_type") or "-",
                    status.get("latest_outcome") or "-",
                    status.get("effective_outcome") or "-",
                    status.get("checked_on") or "-",
                    status.get("next_check_on") or "-",
                    status.get("due_status") or "-",
                    status.get("material_source_id") or "-",
                )
            )
            + " |"
        )
    if not statuses:
        lines.append("| - | - | - | - | - | - | unobserved | - |")
    lines.append("")
    return "\n".join(lines)


def render_status_report(as_of: date | None = None) -> str:
    as_of = as_of or today()
    config = project_config()
    tasks = load_jsonl(TASKS_PATH)
    sources = load_jsonl(SOURCES_PATH)
    logs = load_jsonl(STUDY_LOGS_PATH)
    learning_records = load_jsonl(LEARNING_RECORDS_PATH)
    syllabus_atoms = load_jsonl(SYLLABUS_ATOMS_PATH)
    programs = load_json(PROGRAMS_PATH)
    monitoring = (
        load_json(ADMISSION_MONITORING_PATH)
        if admission_monitoring_enabled(config)
        else None
    )
    task_map = {task.get("id"): task for task in tasks}

    counts = {
        status: sum(task.get("status") == status for task in tasks)
        for status in sorted(TASK_STATUSES)
    }
    source_counts = {
        status: sum(source.get("status") == status for source in sources)
        for status in sorted(SOURCE_STATUSES)
    }
    week_total = weekly_minutes(logs, as_of)
    target_year = config["exam_cycle"]["admission_year"]
    current_programs = [
        program
        for program in programs.get("programs", [])
        if program.get("applicable_year") == target_year
        and program.get("verification_status") == "confirmed_current"
    ]
    baseline_programs = [
        program
        for program in programs.get("programs", [])
        if program.get("verification_status") == "baseline_previous"
    ]
    withdrawn_programs = [
        program
        for program in programs.get("programs", [])
        if program.get("verification_status") == "withdrawn"
    ]

    task_lines = []
    for task in sorted_tasks(tasks):
        blockers = unresolved_blockers(task, task_map)
        task_lines.append(
            "| "
            + " | ".join(
                markdown_cell(value)
                for value in (
                    task.get("id", "-"),
                    task.get("status", "-"),
                    task.get("priority", "-"),
                    task.get("due") or "-",
                    criterion_progress(task),
                    "、".join(blockers) or "-",
                    task.get("title", ""),
                )
            )
            + " |"
        )
    if not task_lines:
        task_lines.append("| - | - | - | - | - | 暂无任务 |")

    cycle = config["exam_cycle"]
    learning_status = render_learning_status(
        as_of=as_of,
        learning_records=learning_records,
        syllabus_atoms=syllabus_atoms,
    ).splitlines()
    monitoring_status = (
        render_admission_monitoring_status(
            as_of=as_of,
            monitoring_data=monitoring,
        ).splitlines()
        if monitoring is not None
        else []
    )
    monitor_summary: list[str] = []
    if monitoring is not None:
        monitor_rows = _derive_monitor_status(monitoring, as_of)
        due_count = sum(
            row.get("due_status") == "due" for row in monitor_rows.values()
        )
        overdue_count = sum(
            row.get("due_status") == "overdue"
            for row in monitor_rows.values()
        )
        monitor_summary = [
            "- 正式招生材料门："
            f"{_annual_material_status(monitoring, as_of)}；"
            f"due {due_count} / overdue {overdue_count}"
        ]
    content = [
        "<!-- generated by scripts/harness.py; DO NOT EDIT -->",
        "# 项目状态",
        "",
        f"- 数据日期：{as_of.isoformat()}",
        f"- Harness：v{config.get('harness_version', 'unknown')}",
        (
            f"- 目标：{cycle['initial_exam_year']} 年底阶段一 / "
            f"{cycle['admission_year']} 级归档 / "
            f"{' + '.join(config['required_subjects'])}"
        ),
        (
            "- 任务："
            f"pending {counts['pending']} / "
            f"in_progress {counts['in_progress']} / "
            f"blocked {counts['blocked']} / done {counts['done']}"
        ),
        (
            "- 来源："
            f"verified {source_counts['verified']} / "
            f"captured {source_counts['captured']} / "
            f"registered {source_counts['registered']} / "
            f"conflict {source_counts['conflict']} / "
            f"superseded {source_counts['superseded']}"
        ),
        f"- 目标年度已确认实体：{len(current_programs)}",
        f"- 往年基线实体：{len(baseline_programs)}",
        f"- 已撤销实体：{len(withdrawn_programs)}",
        f"- 本周学习：{week_total} 分钟（{week_total / 60:.1f} 小时）",
        f"- 结构化学习记录：{len(learning_records)} 条",
        *monitor_summary,
        "",
        "## 质量边界",
        "",
        (
            "- 任务内容门禁：`make quality-worktree`；验证当前工作树内容，"
            "不要求新成果已进入 `HEAD`。"
        ),
        (
            "- Git 路径历史基线：`make quality-local`（`make quality` 等价）；"
            "先验证任务内容，再要求每个项目路径已被 `HEAD` 收录。"
        ),
        (
            "- 干净检出与 PR：`make quality-repo`；使用仓库模式核验并要求 "
            "Git 路径历史基线，不证明相邻私人教材的真实字节。"
        ),
        "- 路径基线不证明已跟踪文件的当前修改已经提交或可从 `HEAD` 恢复。",
        "- 本报告只声明门禁职责，不代表任何命令已经通过；以实际退出码为准。",
        "",
        *learning_status,
        *monitoring_status,
        "## 任务",
        "",
        "| ID | 状态 | 优先级 | 截止 | 验收 | 未完成依赖 | 任务 |",
        "|---|---|---|---|---|---|---|",
        *task_lines,
        "",
        "## 下一步",
        "",
    ]
    next_tasks = actionable_tasks(tasks)
    if next_tasks:
        for task in sorted_tasks(next_tasks)[:5]:
            content.append(f"- {task['id']}：{task['title']}")
    else:
        content.append("- 当前没有可直接推进的任务；检查阻塞项或建立新任务。")
    content.append("")
    return "\n".join(content)


def write_status_report() -> None:
    atomic_write_text(STATUS_REPORT_PATH, render_status_report())


def refresh_status_after_commit(record_type: str) -> None:
    """Warn, but never turn a committed authority write into a retry."""

    try:
        write_status_report()
    except Exception as exc:
        print(
            f"警告：{record_type}已提交，但可再生状态报告刷新失败；"
            f"请修复路径后运行 report：{exc}",
            file=sys.stderr,
        )


def find_task(tasks: list[dict[str, Any]], identifier: str) -> dict[str, Any]:
    for task in tasks:
        if task.get("id") == identifier:
            return task
    raise HarnessError(f"找不到任务：{identifier}")


def source_content_path(record: dict[str, Any]) -> Path | None:
    if record.get("snapshot_path"):
        if not isinstance(record["snapshot_path"], str):
            raise HarnessError("snapshot_path 必须是字符串或 null")
        return resolve_data_path(record["snapshot_path"], snapshot_only=True)
    if record.get("local_path"):
        if not isinstance(record["local_path"], str):
            raise HarnessError("local_path 必须是字符串或 null")
        return resolve_data_path(record["local_path"])
    return None


def source_issues(record: dict[str, Any], stale_days: int) -> list[str]:
    issues: list[str] = []
    identifier = record.get("id", "未知编号")
    if not record.get("title"):
        issues.append(f"{identifier} 缺少标题")
    if not record.get("publisher"):
        issues.append(f"{identifier} 缺少发布者")
    if not record.get("url") and not record.get("local_path"):
        issues.append(f"{identifier} 缺少 URL 或本地路径")
    if record.get("status") != "superseded" and record.get("applicable_year") is None:
        issues.append(f"{identifier} 缺少适用年份")
    if not record.get("claim"):
        issues.append(f"{identifier} 未说明支持的结论")
    checked_at = record.get("checked_at")
    if not checked_at:
        issues.append(f"{identifier} 缺少核验日期")
    else:
        checked_date = parse_date(checked_at, "checked_at")
        if (
            record.get("status") != "superseded"
            and (today() - checked_date).days > stale_days
        ):
            issues.append(
                f"{identifier} 已超过 {stale_days} 天未核验（{checked_at}）"
            )
    if record.get("status") in {"registered", "captured", "conflict"}:
        issues.append(f"{identifier} 状态为 {record['status']}")
    try:
        content_path = source_content_path(record)
    except HarnessError as exc:
        issues.append(f"{identifier} {exc}")
    else:
        if content_path and not content_path.is_file():
            issues.append(f"{identifier} 本地文件不存在：{relative(content_path)}")
        elif (
            content_path
            and record.get("sha256")
            and sha256_file(content_path) != record["sha256"]
        ):
            issues.append(f"{identifier} 内容哈希与登记值不一致")
    return issues


def slugify(value: str) -> str:
    slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", value.strip())
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug or "note"
