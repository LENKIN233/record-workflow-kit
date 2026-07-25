from __future__ import annotations

import argparse

from ..core import (
    STUDY_LOGS_PATH,
    HarnessError,
    file_lock,
    load_jsonl,
    next_id,
    now,
    parse_date,
    required_text,
    today,
    write_jsonl,
)
from ..domain import write_status_report
from ..validation import study_log_validation_errors


def command_study_log(args: argparse.Namespace) -> None:
    if args.minutes <= 0:
        raise HarnessError("--minutes 必须为正整数")
    parsed_log_date = parse_date(args.date, "date") if args.date else today()
    if parsed_log_date > today():
        raise HarnessError("--date 不能晚于今天")
    log_date = parsed_log_date.isoformat()
    subject = required_text(args.subject, "subject")
    topic = required_text(args.topic, "topic")
    with file_lock():
        logs = load_jsonl(STUDY_LOGS_PATH)
        record = {
            "id": next_id(logs, "LOG"),
            "date": log_date,
            "subject": subject,
            "minutes": args.minutes,
            "topic": topic,
            "note": args.note.strip() if args.note else "",
            "created_at": now().isoformat(timespec="seconds"),
        }
        logs.append(record)
        errors = study_log_validation_errors(logs)
        if errors:
            raise HarnessError("；".join(errors))
        write_jsonl(STUDY_LOGS_PATH, logs)
        write_status_report()
    print(
        f"已记录 {record['id']}：{record['subject']} / "
        f"{record['topic']} / {record['minutes']} 分钟"
    )
