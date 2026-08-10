from __future__ import annotations

import argparse
from typing import Any

from ..core import (
    LEARNING_RECORDS_PATH,
    SOURCES_PATH,
    TASKS_PATH,
    HarnessError,
    file_lock,
    format_table,
    load_jsonl,
    next_id,
    now,
    parse_date,
    required_text,
    write_jsonl,
)
from ..domain import (
    criterion_evidence,
    criterion_progress,
    criterion_record_evidence,
    evidence_error,
    evidence_policy_errors,
    find_task,
    record_evidence_error,
    refresh_status_after_commit,
    sorted_tasks,
    unresolved_blockers,
)
from ..validation import source_validation_errors, task_validation_errors


def ensure_tasks_valid(tasks: list[dict[str, Any]]) -> None:
    sources = load_jsonl(SOURCES_PATH)
    source_errors = source_validation_errors(sources)
    if source_errors:
        raise HarnessError("；".join(source_errors))
    source_map = {source.get("id"): source for source in sources}
    learning_records = load_jsonl(LEARNING_RECORDS_PATH)
    learning_record_map = {
        record.get("id"): record
        for record in learning_records
        if isinstance(record.get("id"), str)
    }
    errors = task_validation_errors(tasks, source_map, learning_record_map)
    if errors:
        raise HarnessError("；".join(errors))


def command_task_add(args: argparse.Namespace) -> None:
    due = parse_date(args.due, "due").isoformat() if args.due else None
    descriptions = [item.strip() for item in args.acceptance if item.strip()]
    if not descriptions:
        raise HarnessError("至少提供一个非空 --acceptance")
    criteria = [
        {
            "id": f"AC-{index:02d}",
            "description": description,
            "status": "pending",
            "evidence": [],
            "record_evidence": [],
            "passed_at": None,
        }
        for index, description in enumerate(descriptions, start=1)
    ]
    with file_lock():
        tasks = load_jsonl(TASKS_PATH)
        known_ids = {task.get("id") for task in tasks}
        blockers = list(dict.fromkeys(args.blocked_by or []))
        unknown = [blocker for blocker in blockers if blocker not in known_ids]
        if unknown:
            raise HarnessError(f"前置任务不存在：{', '.join(unknown)}")
        record = {
            "id": next_id(tasks, "TASK"),
            "title": required_text(args.title, "title"),
            "category": required_text(args.category, "category"),
            "due": due,
            "priority": args.priority,
            "status": "pending",
            "acceptance_criteria": criteria,
            "evidence": [],
            "blocked_by": blockers,
            "block_reason": None,
            "created_at": now().isoformat(timespec="seconds"),
            "started_at": None,
            "completed_at": None,
        }
        tasks.append(record)
        ensure_tasks_valid(tasks)
        write_jsonl(TASKS_PATH, tasks)
        refresh_status_after_commit("任务创建")
    print(f"已创建 {record['id']}：{record['title']}")


def command_task_list(args: argparse.Namespace) -> None:
    tasks = load_jsonl(TASKS_PATH)
    task_map = {task.get("id"): task for task in tasks}
    if not args.all:
        tasks = [task for task in tasks if task.get("status") != "done"]
    rows = [
        [
            task.get("id", "-"),
            task.get("status", "-"),
            task.get("priority", "-"),
            task.get("due") or "-",
            criterion_progress(task),
            "、".join(unresolved_blockers(task, task_map)) or "-",
            task.get("title", ""),
        ]
        for task in sorted_tasks(tasks)
    ]
    if rows:
        print(
            format_table(
                ["ID", "状态", "优先级", "截止", "验收", "未完成依赖", "任务"],
                rows,
            )
        )
    else:
        print("没有符合条件的任务。")


def command_task_show(args: argparse.Namespace) -> None:
    tasks = load_jsonl(TASKS_PATH)
    task = find_task(tasks, args.id)
    print(f"{task['id']} {task['title']}")
    print(
        f"状态：{task['status']} / 优先级：{task['priority']} / "
        f"截止：{task.get('due') or '-'}"
    )
    if task.get("block_reason"):
        print(f"阻塞原因：{task['block_reason']}")
    rows = [
        [
            criterion.get("id", "-"),
            criterion.get("status", "-"),
            criterion.get("passed_at") or "-",
            "、".join(criterion.get("evidence", [])) or "-",
            "、".join(criterion.get("record_evidence", [])) or "-",
            criterion.get("description", ""),
        ]
        for criterion in task.get("acceptance_criteria", [])
        if isinstance(criterion, dict)
    ]
    print()
    print("验收条件")
    print(
        format_table(
            ["ID", "状态", "通过时间", "来源/文件证据", "记录证据", "描述"],
            rows,
        )
    )


def command_task_start(args: argparse.Namespace) -> None:
    with file_lock():
        tasks = load_jsonl(TASKS_PATH)
        task = find_task(tasks, args.id)
        if task.get("status") != "pending":
            raise HarnessError(f"{args.id} 当前状态不是 pending")
        task_map = {item.get("id"): item for item in tasks}
        blockers = unresolved_blockers(task, task_map)
        if blockers:
            raise HarnessError(f"{args.id} 仍被以下任务阻塞：{', '.join(blockers)}")
        active = [
            item["id"]
            for item in tasks
            if item.get("status") == "in_progress" and item.get("id") != args.id
        ]
        if active:
            raise HarnessError(
                f"已有进行中任务 {', '.join(active)}；请先完成、阻塞或重开它"
            )
        task["status"] = "in_progress"
        task["started_at"] = now().isoformat(timespec="seconds")
        task["block_reason"] = None
        ensure_tasks_valid(tasks)
        write_jsonl(TASKS_PATH, tasks)
        refresh_status_after_commit("任务开始")
    print(f"已开始 {args.id}：{task['title']}")
    print("验收条件：")
    for criterion in task["acceptance_criteria"]:
        print(f"{criterion['id']}. {criterion['description']}")


def command_task_block(args: argparse.Namespace) -> None:
    reason = required_text(args.reason, "reason")
    with file_lock():
        tasks = load_jsonl(TASKS_PATH)
        task = find_task(tasks, args.id)
        if task.get("status") != "in_progress":
            raise HarnessError(f"{args.id} 当前状态不是 in_progress")
        task["status"] = "blocked"
        task["block_reason"] = reason
        ensure_tasks_valid(tasks)
        write_jsonl(TASKS_PATH, tasks)
        refresh_status_after_commit("任务阻塞")
    print(f"已阻塞 {args.id}：{task['block_reason']}")


def command_task_reopen(args: argparse.Namespace) -> None:
    with file_lock():
        tasks = load_jsonl(TASKS_PATH)
        task = find_task(tasks, args.id)
        if task.get("status") != "done":
            raise HarnessError(f"{args.id} 当前状态不是 done")
        task["status"] = "pending"
        task["block_reason"] = None
        task["started_at"] = None
        task["completed_at"] = None
        for criterion in task.get("acceptance_criteria", []):
            criterion["status"] = "pending"
            criterion["evidence"] = []
            criterion["record_evidence"] = []
            criterion["passed_at"] = None
        task["evidence"] = []
        ensure_tasks_valid(tasks)
        write_jsonl(TASKS_PATH, tasks)
        refresh_status_after_commit("任务重开")
    print(f"已重开 {args.id}")


def command_task_resume(args: argparse.Namespace) -> None:
    with file_lock():
        tasks = load_jsonl(TASKS_PATH)
        task = find_task(tasks, args.id)
        if task.get("status") != "blocked":
            raise HarnessError(f"{args.id} 当前状态不是 blocked")
        task_map = {item.get("id"): item for item in tasks}
        blockers = unresolved_blockers(task, task_map)
        if blockers:
            raise HarnessError(f"{args.id} 仍被以下任务阻塞：{', '.join(blockers)}")
        active = [
            item["id"]
            for item in tasks
            if item.get("status") == "in_progress" and item.get("id") != args.id
        ]
        if active:
            raise HarnessError(
                f"已有进行中任务 {', '.join(active)}；请先完成或阻塞它"
            )
        task["status"] = "in_progress"
        task["block_reason"] = None
        ensure_tasks_valid(tasks)
        write_jsonl(TASKS_PATH, tasks)
        refresh_status_after_commit("任务恢复")
    print(f"已恢复 {args.id}，保留现有验收证据")


def task_criterion(
    task: dict[str, Any], criterion_id: str
) -> dict[str, Any]:
    criterion = next(
        (
            item
            for item in task.get("acceptance_criteria", [])
            if isinstance(item, dict) and item.get("id") == criterion_id
        ),
        None,
    )
    if criterion is None:
        raise HarnessError(f"{task.get('id')} 找不到验收条件：{criterion_id}")
    return criterion


def command_task_criterion_pass(args: argparse.Namespace) -> None:
    with file_lock():
        tasks = load_jsonl(TASKS_PATH)
        sources = load_jsonl(SOURCES_PATH)
        learning_records = load_jsonl(LEARNING_RECORDS_PATH)
        task = find_task(tasks, args.id)
        if task.get("status") != "in_progress":
            raise HarnessError(f"{args.id} 当前状态不是 in_progress")
        criterion = task_criterion(task, args.criterion)
        if criterion.get("status") != "pending":
            raise HarnessError(
                f"{args.id} {args.criterion} 当前状态不是 pending"
            )
        source_map = {source.get("id"): source for source in sources}
        learning_record_map = {
            record.get("id"): record
            for record in learning_records
            if isinstance(record.get("id"), str)
        }
        evidence = list(dict.fromkeys(args.evidence or []))
        record_evidence = list(
            dict.fromkeys(args.record_evidence or [])
        )
        if not evidence and not record_evidence:
            raise HarnessError(
                "至少提供一个 --evidence 或 --record-evidence"
            )
        errors = [
            error
            for item in evidence
            if (
                error := evidence_error(
                    item, source_map, require_verified_source=True
                )
            )
        ]
        errors.extend(
            error
            for item in record_evidence
            if (
                error := record_evidence_error(
                    item,
                    learning_record_map,
                )
            )
        )
        if errors:
            raise HarnessError("；".join(errors))
        criterion["status"] = "passed"
        criterion["evidence"] = evidence
        criterion["record_evidence"] = record_evidence
        criterion["passed_at"] = now().isoformat(timespec="seconds")
        task["evidence"] = criterion_evidence(task)
        ensure_tasks_valid(tasks)
        write_jsonl(TASKS_PATH, tasks)
        refresh_status_after_commit("任务验收")
    print(
        f"已通过 {args.id} {args.criterion}，登记 "
        f"{len(evidence)} 条来源/文件证据、"
        f"{len(record_evidence)} 条记录证据"
    )


def command_task_criterion_reset(args: argparse.Namespace) -> None:
    with file_lock():
        tasks = load_jsonl(TASKS_PATH)
        task = find_task(tasks, args.id)
        if task.get("status") != "in_progress":
            raise HarnessError(f"{args.id} 当前状态不是 in_progress")
        criterion = task_criterion(task, args.criterion)
        if criterion.get("status") != "passed":
            raise HarnessError(
                f"{args.id} {args.criterion} 当前状态不是 passed"
            )
        criterion["status"] = "pending"
        criterion["evidence"] = []
        criterion["record_evidence"] = []
        criterion["passed_at"] = None
        task["evidence"] = criterion_evidence(task)
        ensure_tasks_valid(tasks)
        write_jsonl(TASKS_PATH, tasks)
        refresh_status_after_commit("任务验收重置")
    print(f"已重置 {args.id} {args.criterion}")


def command_task_done(args: argparse.Namespace) -> None:
    with file_lock():
        tasks = load_jsonl(TASKS_PATH)
        sources = load_jsonl(SOURCES_PATH)
        task = find_task(tasks, args.id)
        if task.get("status") != "in_progress":
            raise HarnessError(f"{args.id} 当前状态不是 in_progress")
        criteria = task.get("acceptance_criteria", [])
        if not criteria:
            raise HarnessError(f"{args.id} 没有验收条件，不能完成")
        pending = [
            criterion.get("id", "?")
            for criterion in criteria
            if not isinstance(criterion, dict)
            or criterion.get("status") != "passed"
        ]
        if pending:
            raise HarnessError(
                f"{args.id} 仍有未通过验收条件：{', '.join(pending)}"
            )
        source_map = {source.get("id"): source for source in sources}
        evidence = criterion_evidence(task)
        record_evidence = criterion_record_evidence(task)
        policy_errors = evidence_policy_errors(task, evidence, source_map)
        if policy_errors:
            raise HarnessError("；".join(policy_errors))
        task["evidence"] = evidence
        task["status"] = "done"
        task["completed_at"] = now().isoformat(timespec="seconds")
        task["block_reason"] = None
        ensure_tasks_valid(tasks)
        write_jsonl(TASKS_PATH, tasks)
        refresh_status_after_commit("任务完成")
    print(
        f"已完成 {args.id}，登记 {len(evidence)} 条来源/文件证据、"
        f"{len(record_evidence)} 条记录证据"
    )
