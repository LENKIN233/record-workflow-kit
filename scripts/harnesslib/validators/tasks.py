from __future__ import annotations

import re
from collections import Counter
from typing import Any

from ..core import (
    CRITERION_STATUSES,
    PRIORITY_ORDER,
    TASK_ID_PATTERN,
    TASK_STATUSES,
    TASKS_PATH,
    HarnessError,
    now,
    parse_date,
    parse_datetime,
    research_categories,
)
from ..domain import (
    criterion_evidence,
    criterion_record_evidence,
    evidence_error,
    evidence_policy_errors,
    record_evidence_error,
    unresolved_blockers,
)
from .common import validate_exact_keys


TASK_FIELDS = frozenset(
    {
        "id",
        "title",
        "category",
        "due",
        "priority",
        "status",
        "acceptance_criteria",
        "evidence",
        "blocked_by",
        "block_reason",
        "created_at",
        "started_at",
        "completed_at",
    }
)
CRITERION_FIELDS = frozenset(
    {
        "id",
        "description",
        "status",
        "evidence",
        "record_evidence",
        "passed_at",
    }
)


def task_validation_errors(
    tasks: Any,
    source_map: dict[str, dict[str, Any]],
    learning_record_map: dict[str, dict[str, Any]] | None = None,
) -> list[str]:
    if not isinstance(tasks, list):
        return ["data/tasks.jsonl 顶层必须是数组"]
    errors: list[str] = []
    learning_record_map = learning_record_map or {}
    current_time = now()
    task_map = {
        task["id"]: task
        for task in tasks
        if isinstance(task, dict)
        and isinstance(task.get("id"), str)
    }
    identifier_counts = Counter(
        task["id"]
        for task in tasks
        if isinstance(task, dict)
        and isinstance(task.get("id"), str)
    )
    duplicate_ids = sorted(
        identifier
        for identifier, count in identifier_counts.items()
        if count > 1
    )
    if duplicate_ids:
        errors.append(f"任务 ID 重复：{', '.join(duplicate_ids)}")
    allowed_categories = {*research_categories(), "学习", "Harness"}
    for index, task in enumerate(tasks, start=1):
        if not isinstance(task, dict):
            errors.append(
                f"data/tasks.jsonl 第 {index} 条必须是对象"
            )
            continue
        errors.extend(
            validate_exact_keys(
                task,
                TASK_FIELDS,
                TASKS_PATH,
                index,
            )
        )
        identifier = str(task.get("id", f"第 {index} 条"))
        if not TASK_ID_PATTERN.fullmatch(identifier):
            errors.append(f"任务 ID 格式无效：{identifier}")
        if (
            not isinstance(task.get("title"), str)
            or not task["title"].strip()
        ):
            errors.append(f"{identifier} 缺少任务标题")
        if (
            not isinstance(task.get("category"), str)
            or task.get("category") not in allowed_categories
        ):
            errors.append(f"{identifier} 的 category 不在允许范围")
        if (
            not isinstance(task.get("status"), str)
            or task.get("status") not in TASK_STATUSES
        ):
            errors.append(f"{identifier} 的任务状态无效")
        if (
            not isinstance(task.get("priority"), str)
            or task.get("priority") not in PRIORITY_ORDER
        ):
            errors.append(f"{identifier} 的优先级无效")
        criteria = task.get("acceptance_criteria")
        if not isinstance(criteria, list) or not criteria:
            errors.append(f"{identifier} 必须有非空 acceptance_criteria")
            criteria = []
        criterion_ids: list[str] = []
        criterion_times: list[tuple[str, Any]] = []
        for criterion_index, criterion in enumerate(criteria, start=1):
            if not isinstance(criterion, dict):
                errors.append(
                    f"{identifier} 第 {criterion_index} 个验收条件必须是对象"
                )
                continue
            errors.extend(
                validate_exact_keys(
                    criterion,
                    CRITERION_FIELDS,
                    TASKS_PATH,
                    label=f"{identifier} 第 {criterion_index} 个验收条件",
                )
            )
            criterion_id = str(criterion.get("id", ""))
            criterion_ids.append(criterion_id)
            if not re.fullmatch(r"AC-\d{2,}", criterion_id):
                errors.append(f"{identifier} 验收条件 ID 无效：{criterion_id}")
            if (
                not isinstance(criterion.get("description"), str)
                or not criterion["description"].strip()
            ):
                errors.append(f"{identifier} {criterion_id} 缺少 description")
            criterion_status = criterion.get("status")
            if (
                not isinstance(criterion_status, str)
                or criterion_status not in CRITERION_STATUSES
            ):
                errors.append(f"{identifier} {criterion_id} 状态无效")
            evidence = criterion.get("evidence")
            if not isinstance(evidence, list) or not all(
                isinstance(item, str) and item.strip() for item in evidence
            ):
                errors.append(f"{identifier} {criterion_id} evidence 必须是字符串数组")
                evidence = []
            record_evidence = criterion.get("record_evidence")
            if not isinstance(record_evidence, list) or not all(
                isinstance(item, str) and item.strip()
                for item in record_evidence
            ):
                errors.append(
                    f"{identifier} {criterion_id} "
                    "record_evidence 必须是字符串数组"
                )
                record_evidence = []
            if len(evidence) != len(set(evidence)):
                errors.append(
                    f"{identifier} {criterion_id} evidence 存在重复项"
                )
            if len(record_evidence) != len(set(record_evidence)):
                errors.append(
                    f"{identifier} {criterion_id} record_evidence 存在重复项"
                )
            passed_at = criterion.get("passed_at")
            if criterion_status == "pending":
                if evidence:
                    errors.append(
                        f"{identifier} {criterion_id} pending 状态不应有 evidence"
                    )
                if record_evidence:
                    errors.append(
                        f"{identifier} {criterion_id} pending 状态不应有 "
                        "record_evidence"
                    )
                if passed_at:
                    errors.append(
                        f"{identifier} {criterion_id} pending 状态不应有 passed_at"
                    )
            elif criterion_status == "passed":
                if not evidence and not record_evidence:
                    errors.append(
                        f"{identifier} {criterion_id} passed 状态缺少证据"
                    )
                if not passed_at:
                    errors.append(
                        f"{identifier} {criterion_id} passed 状态缺少 passed_at"
                    )
                else:
                    try:
                        parsed_passed_at = parse_datetime(
                            passed_at, "passed_at"
                        )
                        criterion_times.append((criterion_id, parsed_passed_at))
                        if parsed_passed_at > current_time:
                            errors.append(
                                f"{identifier} {criterion_id} "
                                "passed_at 不能晚于当前时间"
                            )
                    except HarnessError as exc:
                        errors.append(f"{identifier} {criterion_id} {exc}")
                for item in evidence:
                    if error := evidence_error(
                        item, source_map, require_verified_source=True
                    ):
                        errors.append(f"{identifier} {criterion_id} {error}")
                for item in record_evidence:
                    if error := record_evidence_error(
                        item,
                        learning_record_map,
                    ):
                        errors.append(f"{identifier} {criterion_id} {error}")
        if len(criterion_ids) != len(set(criterion_ids)):
            errors.append(f"{identifier} 存在重复验收条件 ID")

        raw_task_evidence = task.get("evidence")
        if not isinstance(raw_task_evidence, list):
            errors.append(f"{identifier} 的 evidence 必须是数组")
            task_evidence: list[str] = []
        elif not all(
            isinstance(item, str) and item.strip()
            for item in raw_task_evidence
        ):
            errors.append(f"{identifier} 的 evidence 必须是非空字符串数组")
            task_evidence = [
                item
                for item in raw_task_evidence
                if isinstance(item, str) and item.strip()
            ]
        else:
            task_evidence = raw_task_evidence
        raw_blockers = task.get("blocked_by")
        blockers_are_list = isinstance(raw_blockers, list)
        if not blockers_are_list:
            errors.append(f"{identifier} 的 blocked_by 必须是数组")
            blockers: list[Any] = []
        else:
            blockers = raw_blockers
            if not all(isinstance(item, str) for item in blockers):
                errors.append(
                    f"{identifier} 的 blocked_by 必须只包含任务 ID"
                )
        valid_blockers = [
            blocker for blocker in blockers if isinstance(blocker, str)
        ]
        for blocker in valid_blockers:
            if blocker == identifier:
                errors.append(f"{identifier} 不能依赖自身")
            elif blocker not in task_map:
                errors.append(f"{identifier} 依赖不存在的任务：{blocker}")
        if task.get("due"):
            try:
                parse_date(task["due"], "due")
            except HarnessError as exc:
                errors.append(f"{identifier} {exc}")
        if not task.get("created_at"):
            errors.append(f"{identifier} 缺少 created_at")
        for field in ("created_at", "started_at", "completed_at"):
            if task.get(field):
                try:
                    parse_datetime(task[field], field)
                except HarnessError as exc:
                    errors.append(f"{identifier} {exc}")
        try:
            created_at = (
                parse_datetime(task["created_at"], "created_at")
                if task.get("created_at")
                else None
            )
            started_at = (
                parse_datetime(task["started_at"], "started_at")
                if task.get("started_at")
                else None
            )
            completed_at = (
                parse_datetime(task["completed_at"], "completed_at")
                if task.get("completed_at")
                else None
            )
        except HarnessError:
            created_at = started_at = completed_at = None
        if created_at and started_at and started_at < created_at:
            errors.append(f"{identifier} started_at 早于 created_at")
        if started_at and completed_at and completed_at < started_at:
            errors.append(f"{identifier} completed_at 早于 started_at")
        for field, value in (
            ("created_at", created_at),
            ("started_at", started_at),
            ("completed_at", completed_at),
        ):
            if value and value > current_time:
                errors.append(f"{identifier} {field} 不能晚于当前时间")
        for criterion_id, passed_at in criterion_times:
            if started_at and passed_at < started_at:
                errors.append(
                    f"{identifier} {criterion_id} passed_at 早于 started_at"
                )
            if completed_at and passed_at > completed_at:
                errors.append(
                    f"{identifier} {criterion_id} passed_at 晚于 completed_at"
                )

        derived_evidence = criterion_evidence(
            {"acceptance_criteria": criteria}
        )
        if task.get("evidence") != derived_evidence:
            errors.append(f"{identifier} 顶层 evidence 与验收条件证据不一致")
        derived_record_evidence = criterion_record_evidence(
            {"acceptance_criteria": criteria}
        )

        status = task.get("status")
        if status == "pending":
            if task.get("started_at"):
                errors.append(f"{identifier} pending 状态不应有 started_at")
            if task.get("completed_at"):
                errors.append(f"{identifier} pending 状态不应有 completed_at")
            if task.get("block_reason"):
                errors.append(f"{identifier} pending 状态不应有 block_reason")
        elif status == "in_progress":
            if not task.get("started_at"):
                errors.append(f"{identifier} in_progress 状态缺少 started_at")
            if task.get("completed_at"):
                errors.append(f"{identifier} in_progress 状态不应有 completed_at")
            if task.get("block_reason"):
                errors.append(f"{identifier} in_progress 状态不应有 block_reason")
            unresolved = (
                unresolved_blockers(task, task_map)
                if blockers_are_list
                and len(valid_blockers) == len(blockers)
                else []
            )
            if unresolved:
                errors.append(
                    f"{identifier} 进行中但仍有未完成依赖：{', '.join(unresolved)}"
                )
        elif status == "blocked":
            if not task.get("started_at"):
                errors.append(f"{identifier} blocked 状态缺少 started_at")
            if not str(task.get("block_reason") or "").strip():
                errors.append(f"{identifier} blocked 状态缺少 block_reason")
            if task.get("completed_at"):
                errors.append(f"{identifier} blocked 状态不应有 completed_at")
        elif status == "done":
            if not task.get("started_at"):
                errors.append(f"{identifier} done 状态缺少 started_at")
            if not task.get("completed_at"):
                errors.append(f"{identifier} done 状态缺少 completed_at")
            if not task.get("evidence") and not derived_record_evidence:
                errors.append(f"{identifier} done 状态缺少证据")
            if task.get("block_reason"):
                errors.append(f"{identifier} done 状态不应有 block_reason")
            if any(
                not isinstance(criterion, dict)
                or criterion.get("status") != "passed"
                for criterion in criteria
            ):
                errors.append(f"{identifier} 仍有未通过的验收条件")
            for evidence in task_evidence:
                if error := evidence_error(
                    evidence, source_map, require_verified_source=True
                ):
                    errors.append(f"{identifier} {error}")
            for evidence in derived_record_evidence:
                if error := record_evidence_error(
                    evidence,
                    learning_record_map,
                ):
                    errors.append(f"{identifier} {error}")
            for error in evidence_policy_errors(
                task, task_evidence, source_map
            ):
                errors.append(f"{identifier} {error}")
            unresolved = (
                unresolved_blockers(task, task_map)
                if blockers_are_list
                and len(valid_blockers) == len(blockers)
                else []
            )
            if unresolved:
                errors.append(
                    f"{identifier} 已完成但仍有未完成依赖：{', '.join(unresolved)}"
                )

    active = [
        str(task.get("id"))
        for task in tasks
        if isinstance(task, dict)
        and task.get("status") == "in_progress"
    ]
    if len(active) > 1:
        errors.append(f"同时存在多个进行中任务：{', '.join(active)}")

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(identifier: str, trail: list[str]) -> None:
        if identifier in visiting:
            cycle = trail[trail.index(identifier) :]
            errors.append(f"任务依赖形成环：{' -> '.join(cycle)}")
            return
        if identifier in visited or identifier not in task_map:
            return
        visiting.add(identifier)
        raw_blockers = task_map[identifier].get("blocked_by", [])
        if isinstance(raw_blockers, list):
            for blocker in raw_blockers:
                if isinstance(blocker, str):
                    visit(blocker, [*trail, blocker])
        visiting.remove(identifier)
        visited.add(identifier)

    for identifier in task_map:
        visit(identifier, [identifier])
    return errors
