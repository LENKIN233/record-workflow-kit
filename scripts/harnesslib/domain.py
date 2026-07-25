from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .core import (
    PRIORITY_ORDER,
    PROGRAMS_PATH,
    ROOT,
    SOURCE_ID_PATTERN,
    SOURCES_PATH,
    SOURCE_STATUSES,
    STATUS_REPORT_PATH,
    STUDY_LOGS_PATH,
    TASKS_PATH,
    TASK_STATUSES,
    HarnessError,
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
    today,
)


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


def render_status_report(as_of: date | None = None) -> str:
    as_of = as_of or today()
    config = project_config()
    tasks = load_jsonl(TASKS_PATH)
    sources = load_jsonl(SOURCES_PATH)
    logs = load_jsonl(STUDY_LOGS_PATH)
    programs = load_json(PROGRAMS_PATH)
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
        "",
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
