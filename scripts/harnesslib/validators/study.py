from __future__ import annotations

from collections import Counter
from typing import Any

from ..core import (
    LOG_ID_PATTERN,
    STUDY_LOGS_PATH,
    HarnessError,
    now,
    parse_date,
    parse_datetime,
)
from .common import validate_exact_keys


STUDY_LOG_FIELDS = frozenset(
    {
        "id",
        "date",
        "subject",
        "minutes",
        "topic",
        "note",
        "created_at",
    }
)


def study_log_validation_errors(
    logs: Any,
) -> list[str]:
    if not isinstance(logs, list):
        return ["data/study_logs.jsonl 顶层必须是数组"]
    errors: list[str] = []
    current_time = now()
    current_date = current_time.date()
    identifier_counts = Counter(
        log["id"]
        for log in logs
        if isinstance(log, dict)
        and isinstance(log.get("id"), str)
    )
    duplicate_ids = sorted(
        identifier
        for identifier, count in identifier_counts.items()
        if count > 1
    )
    if duplicate_ids:
        errors.append(f"学习记录 ID 重复：{', '.join(duplicate_ids)}")
    for index, log in enumerate(logs, start=1):
        if not isinstance(log, dict):
            errors.append(
                f"data/study_logs.jsonl 第 {index} 条必须是对象"
            )
            continue
        errors.extend(
            validate_exact_keys(
                log,
                STUDY_LOG_FIELDS,
                STUDY_LOGS_PATH,
                index,
            )
        )
        identifier = str(log.get("id", f"第 {index} 条"))
        if not LOG_ID_PATTERN.fullmatch(identifier):
            errors.append(f"学习记录 ID 格式无效：{identifier}")
        if (
            not isinstance(log.get("minutes"), int)
            or isinstance(log.get("minutes"), bool)
            or log.get("minutes", 0) <= 0
        ):
            errors.append(f"{identifier} 的学习分钟数必须为正整数")
        if not str(log.get("subject", "")).strip():
            errors.append(f"{identifier} 缺少项目")
        if not str(log.get("topic", "")).strip():
            errors.append(f"{identifier} 缺少主题")
        if not isinstance(log.get("note"), str):
            errors.append(f"{identifier} note 必须是字符串")
        if log.get("date"):
            try:
                parsed_log_date = parse_date(log["date"], "date")
                if parsed_log_date > current_date:
                    errors.append(f"{identifier} date 不能晚于今天")
            except HarnessError as exc:
                errors.append(f"{identifier} {exc}")
        if log.get("created_at"):
            try:
                parsed_created_at = parse_datetime(
                    log["created_at"], "created_at"
                )
                if parsed_created_at > current_time:
                    errors.append(f"{identifier} created_at 不能晚于当前时间")
            except HarnessError as exc:
                errors.append(f"{identifier} {exc}")
        else:
            errors.append(f"{identifier} 缺少 created_at")
    return errors
