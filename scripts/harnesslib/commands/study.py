from __future__ import annotations

import argparse
import re
from datetime import timedelta
from typing import Any

from ..core import (
    LEARNING_RECORDS_PATH,
    SOURCES_PATH,
    STUDY_LOGS_PATH,
    SYLLABUS_ATOMS_PATH,
    HarnessError,
    file_lock,
    load_jsonl,
    next_id,
    now,
    parse_date,
    parse_datetime,
    required_text,
    timezone,
    today,
    write_jsonl,
)
from ..domain import refresh_status_after_commit, render_learning_status
from ..validation import (
    learning_record_validation_errors,
    study_log_validation_errors,
)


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
        refresh_status_after_commit("学习记录")
    print(
        f"已记录 {record['id']}：{record['subject']} / "
        f"{record['topic']} / {record['minutes']} 分钟"
    )


def _record_map(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        record["id"]: record
        for record in records
        if isinstance(record.get("id"), str)
    }


def _atom_evidence(raw_items: list[str] | None) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in raw_items or []:
        if "@" not in raw:
            raise HarnessError(
                "--atom-evidence 必须使用 ATOM-ID@本次实际覆盖范围"
            )
        atom_id, scope = raw.split("@", 1)
        atom_id = required_text(atom_id, "atom_id")
        scope = required_text(scope, "evidence_scope")
        if atom_id in seen:
            raise HarnessError(f"重复 atom evidence：{atom_id}")
        seen.add(atom_id)
        items.append({"atom_id": atom_id, "evidence_scope": scope})
    if not items:
        raise HarnessError("至少提供一个 --atom-evidence")
    return items


def _learning_context() -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, dict[str, Any]],
]:
    records = load_jsonl(LEARNING_RECORDS_PATH)
    atoms = load_jsonl(SYLLABUS_ATOMS_PATH)
    sources = load_jsonl(SOURCES_PATH)
    source_map = {
        source["id"]: source
        for source in sources
        if isinstance(source.get("id"), str)
    }
    return records, atoms, source_map


def _ensure_learning_valid(
    records: list[dict[str, Any]],
    atoms: list[dict[str, Any]],
    source_map: dict[str, dict[str, Any]],
) -> None:
    errors = learning_record_validation_errors(records, atoms, source_map)
    if errors:
        raise HarnessError("；".join(errors))


def _natural_key(value: str) -> tuple[Any, ...]:
    return tuple(
        int(part) if part.isdigit() else part.casefold()
        for part in re.split(r"(\d+)", value)
    )


def command_study_run_add(args: argparse.Namespace) -> None:
    started = parse_datetime(args.started_at, "started_at")
    ended = parse_datetime(args.ended_at, "ended_at")
    if ended <= started:
        raise HarnessError("--ended-at 必须晚于 --started-at")
    if ended > now():
        raise HarnessError("运行结束时间不能晚于当前时间")
    required_questions = list(dict.fromkeys(args.required_question))
    choice_questions = list(dict.fromkeys(args.choice_question or []))
    if len(required_questions) != len(args.required_question):
        raise HarnessError("--required-question 不得重复")
    if len(choice_questions) != len(args.choice_question or []):
        raise HarnessError("--choice-question 不得重复")
    if set(required_questions) & set(choice_questions):
        raise HarnessError("必答题与选答题集合不得重叠")
    if choice_questions and args.chosen_question not in choice_questions:
        raise HarnessError("有选答集合时 --chosen-question 必须属于该集合")
    if not choice_questions and args.chosen_question is not None:
        raise HarnessError("没有选答集合时不得提供 --chosen-question")
    with file_lock():
        records, atoms, source_map = _learning_context()
        record = {
            "id": next_id(records, "RUN"),
            "record_type": "run",
            "subject_code": required_text(args.subject_code, "subject_code"),
            "material_id": required_text(args.material_id, "material_id"),
            "run_kind": args.run_kind,
            "run_date": started.astimezone(timezone()).date().isoformat(),
            "started_at": started.isoformat(timespec="seconds"),
            "ended_at": ended.isoformat(timespec="seconds"),
            "planned_seconds": args.planned_seconds,
            "continuous": args.continuous,
            "resource_mode": args.resource_mode,
            "prior_exposure": args.prior_exposure,
            "exposure_note": args.exposure_note.strip() if args.exposure_note else None,
            "required_question_ids": required_questions,
            "choice_question_ids": choice_questions,
            "chosen_question_id": args.chosen_question,
            "short_cycle_limit": 2,
            "status": "open",
            "created_at": now().isoformat(timespec="seconds"),
            "frozen_at": None,
            "backfill_reason": None,
        }
        records.append(record)
        _ensure_learning_valid(records, atoms, source_map)
        write_jsonl(LEARNING_RECORDS_PATH, records)
        refresh_status_after_commit("学习记录")
    denominator = len(required_questions) + (1 if choice_questions else 0)
    print(
        f"已创建 {record['id']}：{record['subject_code']} / "
        f"固定作答分母 {denominator}"
    )


def command_study_attempt_add(args: argparse.Namespace) -> None:
    started = parse_datetime(args.started_at, "started_at")
    ended = parse_datetime(args.ended_at, "ended_at")
    if ended < started:
        raise HarnessError("--ended-at 不得早于 --started-at")
    if ended > now():
        raise HarnessError("作答结束时间不能晚于当前时间")
    cross_check = "pending" if args.level == "L4" else "not_required"
    with file_lock():
        records, atoms, source_map = _learning_context()
        records_by_id = _record_map(records)
        run = records_by_id.get(args.run_id)
        if not run or run.get("record_type") != "run":
            raise HarnessError(f"找不到运行：{args.run_id}")
        if run.get("status") != "open":
            raise HarnessError(f"{args.run_id} 已冻结，不能追加首次作答")
        allowed_questions = set(run.get("required_question_ids", []))
        chosen = run.get("chosen_question_id")
        if isinstance(chosen, str):
            allowed_questions.add(chosen)
        if args.question_id not in allowed_questions:
            raise HarnessError(
                f"{args.question_id} 不在 {args.run_id} 的作答分母中"
            )
        if any(
            record.get("record_type") == "attempt"
            and record.get("run_id") == args.run_id
            and record.get("question_id") == args.question_id
            for record in records
        ):
            raise HarnessError(
                f"{args.run_id} 已存在题目 {args.question_id} 的作答记录"
            )
        record = {
            "id": next_id(records, "ATT"),
            "record_type": "attempt",
            "run_id": args.run_id,
            "question_id": required_text(args.question_id, "question_id"),
            "attempt_kind": args.attempt_kind,
            "started_at": started.isoformat(timespec="seconds"),
            "ended_at": ended.isoformat(timespec="seconds"),
            "paused_seconds": args.paused_seconds,
            "net_seconds": args.net_seconds,
            "resource_mode": args.resource_mode,
            "answer_exposure": args.answer_exposure,
            "exposure_note": args.exposure_note.strip() if args.exposure_note else None,
            "level": args.level,
            "primary_error": args.primary_error,
            "secondary_error": args.secondary_error,
            "breakpoint": args.breakpoint.strip() if args.breakpoint else None,
            "next_action": required_text(args.next_action, "next_action"),
            "atom_evidence": _atom_evidence(args.atom_evidence),
            "cross_check_status": cross_check,
            "created_at": now().isoformat(timespec="seconds"),
        }
        records.append(record)
        _ensure_learning_valid(records, atoms, source_map)
        write_jsonl(LEARNING_RECORDS_PATH, records)
        refresh_status_after_commit("学习记录")
    print(
        f"已记录 {record['id']}：{record['question_id']} / "
        f"{record['level']} / {record['net_seconds']} 秒"
    )


def command_study_run_freeze(args: argparse.Namespace) -> None:
    with file_lock():
        records, atoms, source_map = _learning_context()
        records_by_id = _record_map(records)
        run = records_by_id.get(args.run_id)
        if not run or run.get("record_type") != "run":
            raise HarnessError(f"找不到运行：{args.run_id}")
        if run.get("status") != "open":
            raise HarnessError(f"{args.run_id} 当前状态不是 open")
        run_date = parse_date(run.get("run_date"), "run_date")
        freeze_moment = now()
        freeze_date = freeze_moment.astimezone(timezone()).date()
        if freeze_date > run_date:
            if args.backfill_reason is None:
                raise HarnessError("非 D0 当日冻结必须提供 --backfill-reason")
            backfill_reason = required_text(
                args.backfill_reason,
                "backfill_reason",
            )
        else:
            if args.backfill_reason is not None:
                raise HarnessError("D0 当日冻结不得提供 --backfill-reason")
            backfill_reason = None
        expected = list(run.get("required_question_ids", []))
        chosen = run.get("chosen_question_id")
        if isinstance(chosen, str):
            expected.append(chosen)
        attempts = [
            record
            for record in records
            if record.get("record_type") == "attempt"
            and record.get("run_id") == args.run_id
        ]
        actual = [str(record.get("question_id")) for record in attempts]
        if sorted(actual) != sorted(expected):
            missing = sorted(set(expected) - set(actual), key=_natural_key)
            extra = sorted(set(actual) - set(expected), key=_natural_key)
            details = []
            if missing:
                details.append("缺少 " + "、".join(missing))
            if extra:
                details.append("多出 " + "、".join(extra))
            raise HarnessError("运行作答集合尚未闭合：" + "；".join(details))
        level_rank = {f"L{number}": number for number in range(4)}
        eligible = [
            attempt
            for attempt in attempts
            if attempt.get("level") in level_rank
            and attempt.get("attempt_kind") in {"initial", "practice"}
        ]
        eligible.sort(
            key=lambda attempt: (
                level_rank[str(attempt["level"])],
                _natural_key(str(attempt["question_id"])),
                str(attempt["id"]),
            )
        )
        short_group = {
            attempt["id"]
            for attempt in eligible[: int(run.get("short_cycle_limit", 0))]
        }
        frozen_at = freeze_moment.isoformat(timespec="seconds")
        cycles: list[dict[str, Any]] = []
        for attempt in eligible:
            d0 = parse_datetime(
                attempt["started_at"], "started_at"
            ).astimezone(timezone()).date()
            cycle = {
                "id": next_id([*records, *cycles], "CYC"),
                "record_type": "cycle",
                "run_id": args.run_id,
                "origin_attempt_id": attempt["id"],
                "subject_code": run["subject_code"],
                "question_id": attempt["question_id"],
                "d0": d0.isoformat(),
                "entry_level": attempt["level"],
                "d1_included": attempt["id"] in short_group,
                "d1_due": (d0 + timedelta(days=1)).isoformat(),
                "d3_included": attempt["id"] in short_group,
                "d3_due": (d0 + timedelta(days=3)).isoformat(),
                "d7_due": (d0 + timedelta(days=7)).isoformat(),
                "frozen_at": frozen_at,
                "created_at": frozen_at,
            }
            cycles.append(cycle)
        run["status"] = "frozen"
        run["frozen_at"] = frozen_at
        run["backfill_reason"] = backfill_reason
        records.extend(cycles)
        _ensure_learning_valid(records, atoms, source_map)
        write_jsonl(LEARNING_RECORDS_PATH, records)
        refresh_status_after_commit("学习记录")
    print(
        f"已冻结 {args.run_id}：创建 {len(cycles)} 个周期，"
        f"D+1/D+3 入组 {len(short_group)} 题"
    )


def _empty_retest(
    identifier: str,
    cycle_id: str,
    stage: str,
    created_at: str,
) -> dict[str, Any]:
    return {
        "id": identifier,
        "record_type": "retest",
        "cycle_id": cycle_id,
        "stage": stage,
        "outcome": "missing",
        "started_at": None,
        "ended_at": None,
        "paused_seconds": None,
        "net_seconds": None,
        "resource_mode": None,
        "answer_exposure": None,
        "exposure_note": None,
        "level": None,
        "primary_error": None,
        "secondary_error": None,
        "breakpoint": None,
        "next_action": None,
        "atom_evidence": [],
        "cross_check_status": "not_applicable",
        "created_at": created_at,
    }


def command_retest_record(args: argparse.Namespace) -> None:
    if args.outcome == "missing":
        completed_only = {
            "--started-at": args.started_at,
            "--ended-at": args.ended_at,
            "--paused-seconds": args.paused_seconds,
            "--net-seconds": args.net_seconds,
            "--resource-mode": args.resource_mode,
            "--answer-exposure": args.answer_exposure,
            "--exposure-note": args.exposure_note,
            "--level": args.level,
            "--primary-error": args.primary_error,
            "--secondary-error": args.secondary_error,
            "--breakpoint": args.breakpoint,
            "--next-action": args.next_action,
            "--atom-evidence": args.atom_evidence,
        }
        unexpected = [
            flag for flag, value in completed_only.items() if value is not None
        ]
        if unexpected:
            raise HarnessError(
                "missing 不得提供 completed 专用参数："
                + "、".join(unexpected)
            )
    else:
        required_completed = {
            "--started-at": args.started_at,
            "--ended-at": args.ended_at,
            "--paused-seconds": args.paused_seconds,
            "--net-seconds": args.net_seconds,
            "--resource-mode": args.resource_mode,
            "--answer-exposure": args.answer_exposure,
            "--level": args.level,
            "--next-action": args.next_action,
            "--atom-evidence": args.atom_evidence,
        }
        missing_fields = [
            flag for flag, value in required_completed.items() if value is None
        ]
        if missing_fields:
            raise HarnessError(
                "completed 复测缺少必填参数："
                + "、".join(missing_fields)
            )
    with file_lock():
        records, atoms, source_map = _learning_context()
        records_by_id = _record_map(records)
        cycle = records_by_id.get(args.cycle_id)
        if not cycle or cycle.get("record_type") != "cycle":
            raise HarnessError(f"找不到复测周期：{args.cycle_id}")
        due_field = {"D+1": "d1_due", "D+3": "d3_due", "D+7": "d7_due"}[
            args.stage
        ]
        included = (
            True
            if args.stage == "D+7"
            else bool(cycle.get({"D+1": "d1_included", "D+3": "d3_included"}[args.stage]))
        )
        if not included:
            raise HarnessError(f"{args.cycle_id} 的 {args.stage} 不入组")
        due = parse_date(cycle[due_field], due_field)
        matching = [
            record
            for record in records
            if record.get("record_type") == "retest"
            and record.get("cycle_id") == args.cycle_id
            and record.get("stage") == args.stage
        ]
        if any(record.get("outcome") == args.outcome for record in matching):
            raise HarnessError(
                f"{args.cycle_id} {args.stage} 已有 {args.outcome} 记录"
            )
        created_at = now().isoformat(timespec="seconds")
        additions: list[dict[str, Any]] = []
        if args.outcome == "missing":
            if due > today():
                raise HarnessError("尚未到期，不能提前登记 missing")
            if any(record.get("outcome") == "completed" for record in matching):
                raise HarnessError("已有按期结果时不能追加 missing")
            additions.append(
                _empty_retest(
                    next_id([*records, *additions], "RET"),
                    args.cycle_id,
                    args.stage,
                    created_at,
                )
            )
        else:
            if not args.started_at or not args.ended_at:
                raise HarnessError("completed 复测必须提供开始和结束时间")
            started = parse_datetime(args.started_at, "started_at")
            ended = parse_datetime(args.ended_at, "ended_at")
            if ended < started:
                raise HarnessError("--ended-at 不得早于 --started-at")
            if ended > now():
                raise HarnessError("复测结束时间不能晚于当前时间")
            actual_date = started.astimezone(timezone()).date()
            if actual_date < due:
                raise HarnessError("复测不能早于冻结到期日")
            has_missing = any(
                record.get("outcome") == "missing" for record in matching
            )
            if actual_date > due and not has_missing:
                additions.append(
                    _empty_retest(
                        next_id([*records, *additions], "RET"),
                        args.cycle_id,
                        args.stage,
                        created_at,
                    )
                )
            cross_check = "pending" if args.level == "L4" else "not_required"
            additions.append(
                {
                    "id": next_id([*records, *additions], "RET"),
                    "record_type": "retest",
                    "cycle_id": args.cycle_id,
                    "stage": args.stage,
                    "outcome": "completed",
                    "started_at": started.isoformat(timespec="seconds"),
                    "ended_at": ended.isoformat(timespec="seconds"),
                    "paused_seconds": args.paused_seconds,
                    "net_seconds": args.net_seconds,
                    "resource_mode": args.resource_mode,
                    "answer_exposure": args.answer_exposure,
                    "exposure_note": (
                        args.exposure_note.strip() if args.exposure_note else None
                    ),
                    "level": args.level,
                    "primary_error": args.primary_error,
                    "secondary_error": args.secondary_error,
                    "breakpoint": args.breakpoint.strip() if args.breakpoint else None,
                    "next_action": required_text(args.next_action, "next_action"),
                    "atom_evidence": _atom_evidence(args.atom_evidence),
                    "cross_check_status": cross_check,
                    "created_at": created_at,
                }
            )
        records.extend(additions)
        _ensure_learning_valid(records, atoms, source_map)
        write_jsonl(LEARNING_RECORDS_PATH, records)
        refresh_status_after_commit("学习记录")
    print("已登记复测：" + "、".join(record["id"] for record in additions))


def command_recall_add(args: argparse.Namespace) -> None:
    recall_date = parse_date(args.date, "date") if args.date else today()
    if recall_date > today():
        raise HarnessError("回忆日期不能晚于今天")
    with file_lock():
        records, atoms, source_map = _learning_context()
        record = {
            "id": next_id(records, "RCL"),
            "record_type": "recall",
            "subject_code": required_text(args.subject_code, "subject_code"),
            "material_id": required_text(args.material_id, "material_id"),
            "prompt_id": required_text(args.prompt_id, "prompt_id"),
            "recall_date": recall_date.isoformat(),
            "resource_mode": args.resource_mode,
            "answer_exposure": args.answer_exposure,
            "exposure_note": args.exposure_note.strip() if args.exposure_note else None,
            "result": args.result,
            "atom_evidence": _atom_evidence(args.atom_evidence),
            "next_action": required_text(args.next_action, "next_action"),
            "created_at": now().isoformat(timespec="seconds"),
        }
        records.append(record)
        _ensure_learning_valid(records, atoms, source_map)
        write_jsonl(LEARNING_RECORDS_PATH, records)
        refresh_status_after_commit("学习记录")
    print(f"已记录 {record['id']}：{record['prompt_id']} / {record['result']}")


def command_learning_review_add(args: argparse.Namespace) -> None:
    reviewed_at = parse_datetime(args.reviewed_at, "reviewed_at")
    if reviewed_at > now():
        raise HarnessError("交叉核验时间不能晚于当前时间")
    with file_lock():
        records, atoms, source_map = _learning_context()
        target = _record_map(records).get(args.target_record_id)
        if not target or target.get("record_type") not in {"attempt", "retest"}:
            raise HarnessError(
                f"找不到 ATT 或 RET 记录：{args.target_record_id}"
            )
        if target.get("record_type") == "retest" and target.get("outcome") != "completed":
            raise HarnessError("missing RET 不能进行结果交叉核验")
        record = {
            "id": next_id(records, "REV"),
            "record_type": "review",
            "target_record_id": args.target_record_id,
            "status": args.status,
            "method": args.method,
            "source_id": args.source_id,
            "reviewed_at": reviewed_at.isoformat(timespec="seconds"),
            "note": required_text(args.note, "note"),
            "created_at": now().isoformat(timespec="seconds"),
        }
        records.append(record)
        _ensure_learning_valid(records, atoms, source_map)
        write_jsonl(LEARNING_RECORDS_PATH, records)
        refresh_status_after_commit("学习记录")
    print(f"已记录 {record['id']}：{args.target_record_id} / {args.status}")


def command_study_status(args: argparse.Namespace) -> None:
    as_of = parse_date(args.as_of, "as_of") if args.as_of else today()
    if as_of > today():
        raise HarnessError("--as-of 不能晚于今天")
    print(render_learning_status(as_of=as_of, subject_code=args.subject_code))
