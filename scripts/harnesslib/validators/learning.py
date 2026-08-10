from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from ..core import (
    ROOT,
    HarnessError,
    now,
    parse_date,
    parse_datetime,
    timezone as project_timezone,
)
from .common import validate_exact_keys


LEARNING_RECORDS_PATH = ROOT / "data" / "learning_records.jsonl"

ATOM_EVIDENCE_FIELDS = frozenset({"atom_id", "evidence_scope"})
RUN_FIELDS = frozenset(
    {
        "id",
        "record_type",
        "subject_code",
        "material_id",
        "run_kind",
        "run_date",
        "started_at",
        "ended_at",
        "planned_seconds",
        "continuous",
        "resource_mode",
        "prior_exposure",
        "exposure_note",
        "required_question_ids",
        "choice_question_ids",
        "chosen_question_id",
        "short_cycle_limit",
        "status",
        "created_at",
        "frozen_at",
        "backfill_reason",
    }
)
ATTEMPT_FIELDS = frozenset(
    {
        "id",
        "record_type",
        "run_id",
        "question_id",
        "attempt_kind",
        "started_at",
        "ended_at",
        "paused_seconds",
        "net_seconds",
        "resource_mode",
        "answer_exposure",
        "exposure_note",
        "level",
        "primary_error",
        "secondary_error",
        "breakpoint",
        "next_action",
        "atom_evidence",
        "cross_check_status",
        "created_at",
    }
)
CYCLE_FIELDS = frozenset(
    {
        "id",
        "record_type",
        "run_id",
        "origin_attempt_id",
        "subject_code",
        "question_id",
        "d0",
        "entry_level",
        "d1_included",
        "d1_due",
        "d3_included",
        "d3_due",
        "d7_due",
        "frozen_at",
        "created_at",
    }
)
RETEST_FIELDS = frozenset(
    {
        "id",
        "record_type",
        "cycle_id",
        "stage",
        "outcome",
        "started_at",
        "ended_at",
        "paused_seconds",
        "net_seconds",
        "resource_mode",
        "answer_exposure",
        "exposure_note",
        "level",
        "primary_error",
        "secondary_error",
        "breakpoint",
        "next_action",
        "atom_evidence",
        "cross_check_status",
        "created_at",
    }
)
RECALL_FIELDS = frozenset(
    {
        "id",
        "record_type",
        "subject_code",
        "material_id",
        "prompt_id",
        "recall_date",
        "resource_mode",
        "answer_exposure",
        "exposure_note",
        "result",
        "atom_evidence",
        "next_action",
        "created_at",
    }
)
REVIEW_FIELDS = frozenset(
    {
        "id",
        "record_type",
        "target_record_id",
        "status",
        "method",
        "source_id",
        "reviewed_at",
        "note",
        "created_at",
    }
)
FIELDS_BY_TYPE = {
    "run": RUN_FIELDS,
    "attempt": ATTEMPT_FIELDS,
    "cycle": CYCLE_FIELDS,
    "retest": RETEST_FIELDS,
    "recall": RECALL_FIELDS,
    "review": REVIEW_FIELDS,
}
ID_PATTERNS = {
    "run": re.compile(r"^RUN-\d{4,12}$"),
    "attempt": re.compile(r"^ATT-\d{4,12}$"),
    "cycle": re.compile(r"^CYC-\d{4,12}$"),
    "retest": re.compile(r"^RET-\d{4,12}$"),
    "recall": re.compile(r"^RCL-\d{4,12}$"),
    "review": re.compile(r"^REV-\d{4,12}$"),
}

RUN_KINDS = frozenset({"diagnostic", "full_paper", "practice"})
RUN_STATUSES = frozenset({"open", "frozen"})
ATTEMPT_KINDS = frozenset({"initial", "practice", "open_book_correction"})
RESOURCE_MODES = frozenset({"closed_book", "open_book", "mixed"})
PRIOR_EXPOSURES = frozenset({"none", "partial", "full", "unknown"})
ANSWER_EXPOSURES = frozenset({"none", "prior", "during", "unknown"})
LEVELS = frozenset({"L0", "L1", "L2", "L3", "L4"})
WEAK_LEVELS = frozenset({"L0", "L1", "L2", "L3"})
ERROR_CODES = frozenset({"K", "C", "M", "A", "P", "T"})
CROSS_CHECK_STATUSES = frozenset(
    {"not_required", "pending", "corroborated", "contradicted"}
)
RETEST_STAGES = frozenset({"D+1", "D+3", "D+7"})
RETEST_OUTCOMES = frozenset({"completed", "missing"})
RECALL_RESULTS = frozenset({"complete", "partial"})
REVIEW_STATUSES = frozenset({"corroborated", "contradicted"})
REVIEW_METHODS = frozenset({"independent_rework", "reference", "official"})


def _label(record: dict[str, Any], index: int) -> str:
    identifier = record.get("id")
    if isinstance(identifier, str) and identifier:
        if len(identifier) <= 64:
            return identifier
        return f"{identifier[:48]}…（长度 {len(identifier)}）"
    return f"data/learning_records.jsonl 第 {index} 条"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _optional_text_errors(value: Any, field: str, label: str) -> list[str]:
    if value is None:
        return []
    if not _nonempty_text(value):
        return [f"{label} {field} 必须是非空字符串或 null"]
    return []


def _enum_errors(
    value: Any,
    allowed: frozenset[str],
    field: str,
    label: str,
) -> list[str]:
    if not isinstance(value, str) or value not in allowed:
        return [f"{label} {field} 无效"]
    return []


def _parse_date_value(
    value: Any,
    field: str,
    label: str,
    errors: list[str],
) -> date | None:
    if not isinstance(value, str):
        errors.append(f"{label} {field} 必须使用 YYYY-MM-DD")
        return None
    try:
        parsed = parse_date(value, field)
    except HarnessError as exc:
        errors.append(f"{label} {exc}")
        return None
    if parsed.isoformat() != value:
        errors.append(f"{label} {field} 必须使用 YYYY-MM-DD")
        return None
    return parsed


def _parse_datetime_value(
    value: Any,
    field: str,
    label: str,
    errors: list[str],
    *,
    nullable: bool = False,
) -> datetime | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        errors.append(f"{label} {field} 必须是含时区的 ISO 8601 时间")
        return None
    try:
        return parse_datetime(value, field)
    except HarnessError as exc:
        errors.append(f"{label} {exc}")
        return None


def _natural_key(value: str) -> tuple[Any, ...]:
    return tuple(
        int(part) if part.isdigit() else part.casefold()
        for part in re.split(r"(\d+)", value)
    )


def _question_list_errors(value: Any, field: str, label: str) -> list[str]:
    if not isinstance(value, list) or not all(_nonempty_text(item) for item in value):
        return [f"{label} {field} 必须是非空字符串数组"]
    if len(value) != len(set(value)):
        return [f"{label} {field} 不得重复"]
    return []


def _exposure_note_errors(
    exposure: Any,
    note: Any,
    label: str,
    *,
    field: str,
) -> list[str]:
    errors = _optional_text_errors(note, "exposure_note", label)
    if exposure != "none" and note is None:
        errors.append(f"{label} {field} 不是 none 时必须填写 exposure_note")
    return errors


def _timing_errors(
    record: dict[str, Any],
    label: str,
    current: datetime,
) -> tuple[list[str], datetime | None, datetime | None]:
    errors: list[str] = []
    started = _parse_datetime_value(record.get("started_at"), "started_at", label, errors)
    ended = _parse_datetime_value(record.get("ended_at"), "ended_at", label, errors)
    paused = record.get("paused_seconds")
    net = record.get("net_seconds")
    if not _is_int(paused) or paused < 0:
        errors.append(f"{label} paused_seconds 必须是非负整数")
    if not _is_int(net) or net < 0:
        errors.append(f"{label} net_seconds 必须是非负整数")
    level = record.get("level")
    if (
        isinstance(level, str)
        and level in {"L1", "L2", "L3", "L4"}
        and _is_int(net)
        and net == 0
    ):
        errors.append(f"{label} L1—L4 的 net_seconds 必须为正整数")
    if started is not None and started > current:
        errors.append(f"{label} started_at 不能晚于当前时间")
    if ended is not None and ended > current:
        errors.append(f"{label} ended_at 不能晚于当前时间")
    if started is not None and ended is not None:
        if ended < started:
            errors.append(f"{label} ended_at 不得早于 started_at")
        elif _is_int(paused) and _is_int(net):
            wall_seconds = (ended - started).total_seconds()
            if wall_seconds != paused + net:
                errors.append(
                    f"{label} net_seconds + paused_seconds 必须等于起止时间秒数"
                )
    return errors, started, ended


def _answer_shape_errors(record: dict[str, Any], label: str) -> list[str]:
    errors: list[str] = []
    level = record.get("level")
    errors.extend(_enum_errors(level, LEVELS, "level", label))
    primary = record.get("primary_error")
    secondary = record.get("secondary_error")
    if primary is not None and (
        not isinstance(primary, str) or primary not in ERROR_CODES
    ):
        errors.append(f"{label} primary_error 无效")
    if secondary is not None and (
        not isinstance(secondary, str) or secondary not in ERROR_CODES
    ):
        errors.append(f"{label} secondary_error 无效")
    if isinstance(level, str) and level in WEAK_LEVELS:
        if primary is None:
            errors.append(f"{label} L0—L3 必须填写有效 primary_error")
        if not _nonempty_text(record.get("breakpoint")):
            errors.append(f"{label} L0—L3 必须填写 breakpoint")
    elif level == "L4":
        if primary is not None or secondary is not None:
            errors.append(f"{label} L4 不得填写错因")
        errors.extend(_optional_text_errors(record.get("breakpoint"), "breakpoint", label))
    else:
        errors.extend(_optional_text_errors(record.get("breakpoint"), "breakpoint", label))
    if primary is not None and secondary == primary:
        errors.append(f"{label} primary_error 与 secondary_error 不得相同")
    if not _nonempty_text(record.get("next_action")):
        errors.append(f"{label} next_action 必须是非空字符串")
    cross_check = record.get("cross_check_status")
    errors.extend(
        _enum_errors(
            cross_check,
            CROSS_CHECK_STATUSES,
            "cross_check_status",
            label,
        )
    )
    if level == "L4" and cross_check == "not_required":
        errors.append(f"{label} L4 不得把交叉核验标为 not_required")
    if isinstance(level, str) and level in WEAK_LEVELS and cross_check != "not_required":
        errors.append(f"{label} L0—L3 的 cross_check_status 必须为 not_required")
    if level == "L4" and cross_check != "pending":
        errors.append(f"{label} L4 的原始交叉核验状态必须为 pending")
    return errors


def _atom_evidence_errors(
    value: Any,
    atom_map: dict[str, dict[str, Any]],
    subject_code: str | None,
    label: str,
    *,
    allow_empty: bool = False,
) -> list[str]:
    if not isinstance(value, list):
        return [f"{label} atom_evidence 必须是数组"]
    if not value and not allow_empty:
        return [f"{label} atom_evidence 不得为空"]
    errors: list[str] = []
    identifiers: list[str] = []
    for index, item in enumerate(value, start=1):
        item_label = f"{label} atom_evidence 第 {index} 项"
        if not isinstance(item, dict):
            errors.append(f"{item_label}必须是对象")
            continue
        errors.extend(
            validate_exact_keys(
                item,
                ATOM_EVIDENCE_FIELDS,
                LEARNING_RECORDS_PATH,
                label=item_label,
            )
        )
        atom_id = item.get("atom_id")
        scope = item.get("evidence_scope")
        if not _nonempty_text(atom_id):
            errors.append(f"{item_label} atom_id 必须是非空字符串")
            continue
        identifiers.append(atom_id)
        if not _nonempty_text(scope):
            errors.append(f"{item_label} evidence_scope 必须是非空字符串")
        atom = atom_map.get(atom_id)
        if atom is None:
            errors.append(f"{item_label}引用不存在的 atom：{atom_id}")
        elif subject_code is not None and atom.get("subject_code") != subject_code:
            errors.append(f"{item_label} atom 与记录科目不一致：{atom_id}")
    duplicates = sorted(
        identifier
        for identifier, count in Counter(identifiers).items()
        if count > 1
    )
    if duplicates:
        errors.append(f"{label} atom_evidence 重复：{', '.join(duplicates)}")
    return errors


def _created_at_errors(
    record: dict[str, Any],
    label: str,
    current: datetime,
) -> tuple[list[str], datetime | None]:
    errors: list[str] = []
    created = _parse_datetime_value(record.get("created_at"), "created_at", label, errors)
    if created is not None and created > current:
        errors.append(f"{label} created_at 不能晚于当前时间")
    return errors, created


def learning_record_validation_errors(
    records: Any,
    atoms: Any,
    source_map: Any,
    *,
    current_time: datetime | None = None,
) -> list[str]:
    """Validate the exact v5 learning-event ledger contract.

    Current atom states are intentionally absent from this schema: reports
    derive N/R/E/S from these immutable evidence records.
    """

    if not isinstance(records, list):
        return ["data/learning_records.jsonl 顶层必须是数组"]
    if not isinstance(atoms, list):
        return ["data/syllabus_atoms.jsonl 顶层必须是数组"]
    if not isinstance(source_map, dict):
        return ["source_map 必须是对象"]
    current = current_time or now()
    if not isinstance(current, datetime) or current.tzinfo is None:
        raise TypeError("current_time must be a timezone-aware datetime")
    current_date = current.astimezone(project_timezone()).date()

    errors: list[str] = []
    atom_map: dict[str, dict[str, Any]] = {}
    atom_counts: Counter[str] = Counter()
    for atom in atoms:
        if isinstance(atom, dict) and isinstance(atom.get("id"), str):
            atom_counts[atom["id"]] += 1
            atom_map[atom["id"]] = atom
    duplicate_atoms = sorted(identifier for identifier, count in atom_counts.items() if count > 1)
    if duplicate_atoms:
        errors.append("考纲 atom ID 重复：" + ", ".join(duplicate_atoms))
    valid_subjects = {
        atom.get("subject_code")
        for atom in atom_map.values()
        if isinstance(atom.get("subject_code"), str)
    }

    typed_records: dict[str, list[dict[str, Any]]] = defaultdict(list)
    identifiers: list[str] = []
    record_labels: dict[int, str] = {}

    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            errors.append(f"data/learning_records.jsonl 第 {index} 条必须是对象")
            continue
        label = _label(record, index)
        record_labels[id(record)] = label
        record_type = record.get("record_type")
        if not isinstance(record_type, str) or record_type not in FIELDS_BY_TYPE:
            errors.append(f"{label} record_type 无效")
            continue
        typed_records[record_type].append(record)
        errors.extend(
            validate_exact_keys(
                record,
                FIELDS_BY_TYPE[record_type],
                LEARNING_RECORDS_PATH,
                label=label,
            )
        )
        identifier = record.get("id")
        if not isinstance(identifier, str) or not ID_PATTERNS[record_type].fullmatch(identifier):
            errors.append(f"{label} ID 格式与 record_type 不匹配")
        else:
            identifiers.append(identifier)
        created_errors, _ = _created_at_errors(record, label, current)
        errors.extend(created_errors)

    duplicates = sorted(
        identifier
        for identifier, count in Counter(identifiers).items()
        if count > 1
    )
    if duplicates:
        errors.append("学习记录 ID 重复：" + ", ".join(duplicates))
    record_map = {
        record["id"]: record
        for record in records
        if isinstance(record, dict) and isinstance(record.get("id"), str)
    }

    # Per-type scalar validation.
    for run in typed_records["run"]:
        label = record_labels[id(run)]
        subject = run.get("subject_code")
        if not _nonempty_text(subject) or subject not in valid_subjects:
            errors.append(f"{label} subject_code 不在考纲科目中")
        material_id = run.get("material_id")
        if not _nonempty_text(material_id) or material_id not in source_map:
            errors.append(f"{label} material_id 引用不存在的来源")
        errors.extend(_enum_errors(run.get("run_kind"), RUN_KINDS, "run_kind", label))
        errors.extend(_enum_errors(run.get("resource_mode"), RESOURCE_MODES, "resource_mode", label))
        errors.extend(_enum_errors(run.get("prior_exposure"), PRIOR_EXPOSURES, "prior_exposure", label))
        errors.extend(_enum_errors(run.get("status"), RUN_STATUSES, "status", label))
        errors.extend(
            _exposure_note_errors(
                run.get("prior_exposure"),
                run.get("exposure_note"),
                label,
                field="prior_exposure",
            )
        )
        run_date = _parse_date_value(run.get("run_date"), "run_date", label, errors)
        started = _parse_datetime_value(run.get("started_at"), "started_at", label, errors)
        ended = _parse_datetime_value(run.get("ended_at"), "ended_at", label, errors)
        if started is not None and started > current:
            errors.append(f"{label} started_at 不能晚于当前时间")
        if ended is not None and ended > current:
            errors.append(f"{label} ended_at 不能晚于当前时间")
        if started is not None and ended is not None and ended <= started:
            errors.append(f"{label} ended_at 必须晚于 started_at")
        if run_date is not None:
            if run_date > current_date:
                errors.append(f"{label} run_date 不能晚于今天")
            if started is not None and run_date != started.astimezone(project_timezone()).date():
                errors.append(f"{label} run_date 必须等于 started_at 的项目时区日期")
        if not _is_int(run.get("planned_seconds")) or run.get("planned_seconds", 0) <= 0:
            errors.append(f"{label} planned_seconds 必须是正整数")
        if not isinstance(run.get("continuous"), bool):
            errors.append(f"{label} continuous 必须是布尔值")
        if run.get("short_cycle_limit") != 2:
            errors.append(f"{label} short_cycle_limit 必须固定为 2")
        required = run.get("required_question_ids")
        choices = run.get("choice_question_ids")
        errors.extend(_question_list_errors(required, "required_question_ids", label))
        errors.extend(_question_list_errors(choices, "choice_question_ids", label))
        if isinstance(required, list) and not required:
            errors.append(f"{label} required_question_ids 不得为空")
        if (
            isinstance(required, list)
            and isinstance(choices, list)
            and all(isinstance(item, str) for item in [*required, *choices])
            and set(required) & set(choices)
        ):
            errors.append(f"{label} 必答题与选答题集合不得重叠")
        chosen = run.get("chosen_question_id")
        if isinstance(choices, list) and choices:
            if len(choices) != 2:
                errors.append(f"{label} choice_question_ids 必须恰有两项")
            if not _nonempty_text(chosen) or chosen not in choices:
                errors.append(f"{label} chosen_question_id 必须是选答集合中的唯一选择")
        elif chosen is not None:
            errors.append(f"{label} 无选答集合时 chosen_question_id 必须为 null")
        frozen = _parse_datetime_value(run.get("frozen_at"), "frozen_at", label, errors, nullable=True)
        backfill_reason = run.get("backfill_reason")
        errors.extend(
            _optional_text_errors(
                backfill_reason,
                "backfill_reason",
                label,
            )
        )
        created = None
        try:
            created = parse_datetime(run.get("created_at"), "created_at")
        except (HarnessError, TypeError):
            pass
        if ended is not None and created is not None and created < ended:
            errors.append(f"{label} created_at 不得早于 ended_at")
        if run.get("status") == "open" and run.get("frozen_at") is not None:
            errors.append(f"{label} open 运行 frozen_at 必须为 null")
        if run.get("status") == "open" and backfill_reason is not None:
            errors.append(f"{label} open 运行 backfill_reason 必须为 null")
        if run.get("status") == "frozen":
            if frozen is None:
                errors.append(f"{label} frozen 运行必须有 frozen_at")
            else:
                if frozen > current:
                    errors.append(f"{label} frozen_at 不能晚于当前时间")
                if ended is not None and frozen < ended:
                    errors.append(f"{label} frozen_at 不得早于 ended_at")
                if created is not None and frozen < created:
                    errors.append(f"{label} frozen_at 不得早于 created_at")
                if run_date is not None:
                    frozen_date = frozen.astimezone(project_timezone()).date()
                    if frozen_date > run_date and not _nonempty_text(backfill_reason):
                        errors.append(
                            f"{label} 非 D0 当日冻结必须填写 backfill_reason"
                        )
                    if frozen_date == run_date and backfill_reason is not None:
                        errors.append(
                            f"{label} D0 当日冻结的 backfill_reason 必须为 null"
                        )

    for attempt in typed_records["attempt"]:
        label = record_labels[id(attempt)]
        if not _nonempty_text(attempt.get("run_id")):
            errors.append(f"{label} run_id 必须是非空字符串")
        if not _nonempty_text(attempt.get("question_id")):
            errors.append(f"{label} question_id 必须是非空字符串")
        errors.extend(_enum_errors(attempt.get("attempt_kind"), ATTEMPT_KINDS, "attempt_kind", label))
        timing_errors, _, ended = _timing_errors(attempt, label, current)
        errors.extend(timing_errors)
        errors.extend(_enum_errors(attempt.get("resource_mode"), RESOURCE_MODES, "resource_mode", label))
        errors.extend(_enum_errors(attempt.get("answer_exposure"), ANSWER_EXPOSURES, "answer_exposure", label))
        errors.extend(
            _exposure_note_errors(
                attempt.get("answer_exposure"),
                attempt.get("exposure_note"),
                label,
                field="answer_exposure",
            )
        )
        errors.extend(_answer_shape_errors(attempt, label))
        if attempt.get("attempt_kind") == "open_book_correction" and attempt.get("resource_mode") == "closed_book":
            errors.append(f"{label} open_book_correction 不得标为 closed_book")
        try:
            created = parse_datetime(attempt.get("created_at"), "created_at")
        except (HarnessError, TypeError):
            created = None
        if ended is not None and created is not None and created < ended:
            errors.append(f"{label} created_at 不得早于 ended_at")
        raw_run_id = attempt.get("run_id")
        run = record_map.get(raw_run_id) if isinstance(raw_run_id, str) else None
        subject_code = (
            run.get("subject_code")
            if isinstance(run, dict)
            and run.get("record_type") == "run"
            and isinstance(run.get("subject_code"), str)
            else None
        )
        errors.extend(
            _atom_evidence_errors(
                attempt.get("atom_evidence"),
                atom_map,
                subject_code,
                label,
            )
        )

    for cycle in typed_records["cycle"]:
        label = record_labels[id(cycle)]
        for field in ("run_id", "origin_attempt_id", "subject_code", "question_id"):
            if not _nonempty_text(cycle.get(field)):
                errors.append(f"{label} {field} 必须是非空字符串")
        if (
            not isinstance(cycle.get("subject_code"), str)
            or cycle.get("subject_code") not in valid_subjects
        ):
            errors.append(f"{label} subject_code 不在考纲科目中")
        if (
            not isinstance(cycle.get("entry_level"), str)
            or cycle.get("entry_level") not in WEAK_LEVELS
        ):
            errors.append(f"{label} entry_level 必须是 L0—L3")
        for field in ("d1_included", "d3_included"):
            if not isinstance(cycle.get(field), bool):
                errors.append(f"{label} {field} 必须是布尔值")
        d0 = _parse_date_value(cycle.get("d0"), "d0", label, errors)
        due_values = {
            offset: _parse_date_value(cycle.get(field), field, label, errors)
            for offset, field in ((1, "d1_due"), (3, "d3_due"), (7, "d7_due"))
        }
        if d0 is not None:
            if d0 > current_date:
                errors.append(f"{label} d0 不能晚于今天")
            for offset, due in due_values.items():
                if due is not None and due != d0 + timedelta(days=offset):
                    errors.append(f"{label} d{offset}_due 必须等于 D0+{offset}")
        if cycle.get("d1_included") != cycle.get("d3_included"):
            errors.append(f"{label} D+1 与 D+3 必须使用同一冻结入组结果")
        frozen = _parse_datetime_value(cycle.get("frozen_at"), "frozen_at", label, errors)
        if frozen is not None and frozen > current:
            errors.append(f"{label} frozen_at 不能晚于当前时间")
        if frozen is not None and d0 is not None:
            if frozen.astimezone(project_timezone()).date() < d0:
                errors.append(f"{label} frozen_at 不得早于 d0")

    for retest in typed_records["retest"]:
        label = record_labels[id(retest)]
        if not _nonempty_text(retest.get("cycle_id")):
            errors.append(f"{label} cycle_id 必须是非空字符串")
        errors.extend(_enum_errors(retest.get("stage"), RETEST_STAGES, "stage", label))
        errors.extend(_enum_errors(retest.get("outcome"), RETEST_OUTCOMES, "outcome", label))
        if retest.get("outcome") == "missing":
            null_fields = (
                "started_at",
                "ended_at",
                "paused_seconds",
                "net_seconds",
                "resource_mode",
                "answer_exposure",
                "exposure_note",
                "level",
                "primary_error",
                "secondary_error",
                "breakpoint",
                "next_action",
            )
            nonnull = [field for field in null_fields if retest.get(field) is not None]
            if nonnull:
                errors.append(f"{label} missing 记录字段必须为 null：{', '.join(nonnull)}")
            if retest.get("atom_evidence") != []:
                errors.append(f"{label} missing 记录 atom_evidence 必须为空数组")
            if retest.get("cross_check_status") != "not_applicable":
                errors.append(f"{label} missing 记录 cross_check_status 必须为 not_applicable")
        elif retest.get("outcome") == "completed":
            timing_errors, _, ended = _timing_errors(retest, label, current)
            errors.extend(timing_errors)
            errors.extend(_enum_errors(retest.get("resource_mode"), RESOURCE_MODES, "resource_mode", label))
            errors.extend(_enum_errors(retest.get("answer_exposure"), ANSWER_EXPOSURES, "answer_exposure", label))
            errors.extend(
                _exposure_note_errors(
                    retest.get("answer_exposure"),
                    retest.get("exposure_note"),
                    label,
                    field="answer_exposure",
                )
            )
            errors.extend(_answer_shape_errors(retest, label))
            try:
                created = parse_datetime(retest.get("created_at"), "created_at")
            except (HarnessError, TypeError):
                created = None
            if ended is not None and created is not None and created < ended:
                errors.append(f"{label} created_at 不得早于 ended_at")
        raw_cycle_id = retest.get("cycle_id")
        cycle = (
            record_map.get(raw_cycle_id)
            if isinstance(raw_cycle_id, str)
            else None
        )
        subject_code = (
            cycle.get("subject_code")
            if isinstance(cycle, dict)
            and cycle.get("record_type") == "cycle"
            and isinstance(cycle.get("subject_code"), str)
            else None
        )
        errors.extend(
            _atom_evidence_errors(
                retest.get("atom_evidence"),
                atom_map,
                subject_code,
                label,
                allow_empty=retest.get("outcome") == "missing",
            )
        )

    for recall in typed_records["recall"]:
        label = record_labels[id(recall)]
        subject = recall.get("subject_code")
        if not _nonempty_text(subject) or subject not in valid_subjects:
            errors.append(f"{label} subject_code 不在考纲科目中")
        if not _nonempty_text(recall.get("material_id")) or recall.get("material_id") not in source_map:
            errors.append(f"{label} material_id 引用不存在的来源")
        if not _nonempty_text(recall.get("prompt_id")):
            errors.append(f"{label} prompt_id 必须是非空字符串")
        recall_date = _parse_date_value(recall.get("recall_date"), "recall_date", label, errors)
        if recall_date is not None and recall_date > current_date:
            errors.append(f"{label} recall_date 不能晚于今天")
        errors.extend(_enum_errors(recall.get("resource_mode"), RESOURCE_MODES, "resource_mode", label))
        errors.extend(_enum_errors(recall.get("answer_exposure"), ANSWER_EXPOSURES, "answer_exposure", label))
        errors.extend(
            _exposure_note_errors(
                recall.get("answer_exposure"),
                recall.get("exposure_note"),
                label,
                field="answer_exposure",
            )
        )
        errors.extend(_enum_errors(recall.get("result"), RECALL_RESULTS, "result", label))
        if not _nonempty_text(recall.get("next_action")):
            errors.append(f"{label} next_action 必须是非空字符串")
        errors.extend(
            _atom_evidence_errors(
                recall.get("atom_evidence"),
                atom_map,
                subject if isinstance(subject, str) else None,
                label,
            )
        )

    for review in typed_records["review"]:
        label = record_labels[id(review)]
        if not _nonempty_text(review.get("target_record_id")):
            errors.append(f"{label} target_record_id 必须是非空字符串")
        errors.extend(_enum_errors(review.get("status"), REVIEW_STATUSES, "status", label))
        errors.extend(_enum_errors(review.get("method"), REVIEW_METHODS, "method", label))
        reviewed = _parse_datetime_value(review.get("reviewed_at"), "reviewed_at", label, errors)
        if reviewed is not None and reviewed > current:
            errors.append(f"{label} reviewed_at 不能晚于当前时间")
        if not _nonempty_text(review.get("note")):
            errors.append(f"{label} note 必须是非空字符串")
        method = review.get("method")
        source_id = review.get("source_id")
        if method == "independent_rework":
            if source_id is not None:
                errors.append(f"{label} independent_rework 的 source_id 必须为 null")
        elif isinstance(method, str) and method in {"reference", "official"}:
            if not _nonempty_text(source_id) or source_id not in source_map:
                errors.append(f"{label} {method} 必须引用存在的 source_id")
            elif method == "official":
                source = source_map[source_id]
                if (
                    not isinstance(source, dict)
                    or source.get("kind") != "official"
                    or source.get("status") not in {"verified", "superseded"}
                ):
                    errors.append(f"{label} official 核验必须引用可信官方来源")

    # Cross-record validation.
    attempts_by_run_question: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for attempt in typed_records["attempt"]:
        label = record_labels[id(attempt)]
        raw_run_id = attempt.get("run_id")
        run = record_map.get(raw_run_id) if isinstance(raw_run_id, str) else None
        if not isinstance(run, dict) or run.get("record_type") != "run":
            errors.append(f"{label}引用不存在的 run：{attempt.get('run_id')}")
            continue
        question_id = attempt.get("question_id")
        raw_required = run.get("required_question_ids")
        allowed = (
            {item for item in raw_required if isinstance(item, str)}
            if isinstance(raw_required, list)
            else set()
        )
        chosen = run.get("chosen_question_id")
        if isinstance(chosen, str):
            allowed.add(chosen)
        if not isinstance(question_id, str) or question_id not in allowed:
            errors.append(f"{label} question_id 不在运行的冻结作答分母中")
        if isinstance(question_id, str):
            attempts_by_run_question[(str(run.get("id")), question_id)].append(attempt)
        started = None
        ended = None
        try:
            started = parse_datetime(attempt.get("started_at"), "started_at")
            ended = parse_datetime(attempt.get("ended_at"), "ended_at")
        except (HarnessError, TypeError):
            pass
        try:
            run_started = parse_datetime(run.get("started_at"), "started_at")
            run_ended = parse_datetime(run.get("ended_at"), "ended_at")
        except (HarnessError, TypeError):
            run_started = run_ended = None
        if started is not None and ended is not None and run_started is not None and run_ended is not None:
            if started < run_started or ended > run_ended:
                errors.append(f"{label} 起止时间必须落在 run 起止时间内")
        if run.get("resource_mode") != "mixed" and attempt.get("resource_mode") != run.get("resource_mode"):
            errors.append(f"{label} resource_mode 与非 mixed 运行不一致")
        if run.get("status") == "frozen":
            frozen = run.get("frozen_at")
            created = attempt.get("created_at")
            try:
                if parse_datetime(created, "created_at") > parse_datetime(frozen, "frozen_at"):
                    errors.append(f"{label} 不得在 run 冻结后追加")
            except (HarnessError, TypeError):
                pass

    for (run_id, question_id), matching in attempts_by_run_question.items():
        if len(matching) > 1:
            errors.append(f"{run_id} 题目 {question_id} 存在重复 attempt")

    for run in typed_records["run"]:
        run_id = run.get("id")
        if run.get("continuous") is not True or not isinstance(run_id, str):
            continue
        intervals: list[tuple[datetime, datetime, str]] = []
        for (matching_run, _), matching in attempts_by_run_question.items():
            if matching_run != run_id:
                continue
            for attempt in matching:
                try:
                    started = parse_datetime(attempt.get("started_at"), "started_at")
                    ended = parse_datetime(attempt.get("ended_at"), "ended_at")
                except (HarnessError, TypeError):
                    continue
                intervals.append((started, ended, str(attempt.get("id"))))
        latest_end: datetime | None = None
        latest_identifier: str | None = None
        for started, ended, identifier in sorted(intervals):
            if latest_end is not None and started < latest_end:
                errors.append(
                    f"{run_id} continuous 运行的作答时段重叠："
                    f"{latest_identifier} / {identifier}"
                )
            if latest_end is None or ended > latest_end:
                latest_end = ended
                latest_identifier = identifier

    cycles_by_attempt: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cycles_by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cycle in typed_records["cycle"]:
        label = record_labels[id(cycle)]
        raw_run_id = cycle.get("run_id")
        raw_attempt_id = cycle.get("origin_attempt_id")
        run = record_map.get(raw_run_id) if isinstance(raw_run_id, str) else None
        attempt = (
            record_map.get(raw_attempt_id)
            if isinstance(raw_attempt_id, str)
            else None
        )
        if not isinstance(run, dict) or run.get("record_type") != "run":
            errors.append(f"{label}引用不存在的 run：{cycle.get('run_id')}")
            continue
        if run.get("status") != "frozen":
            errors.append(f"{label}只能属于 frozen run")
        if not isinstance(attempt, dict) or attempt.get("record_type") != "attempt":
            errors.append(f"{label}引用不存在的 origin attempt：{cycle.get('origin_attempt_id')}")
            continue
        cycles_by_attempt[str(attempt.get("id"))].append(cycle)
        cycles_by_run[str(run.get("id"))].append(cycle)
        if attempt.get("run_id") != run.get("id"):
            errors.append(f"{label} origin attempt 不属于所引用 run")
        attempt_kind = attempt.get("attempt_kind")
        attempt_level = attempt.get("level")
        if (
            not isinstance(attempt_kind, str)
            or attempt_kind not in {"initial", "practice"}
            or not isinstance(attempt_level, str)
            or attempt_level not in WEAK_LEVELS
        ):
            errors.append(f"{label} origin attempt 不符合自动建周期条件")
        if cycle.get("subject_code") != run.get("subject_code"):
            errors.append(f"{label} subject_code 与 run 不一致")
        if cycle.get("question_id") != attempt.get("question_id"):
            errors.append(f"{label} question_id 与 origin attempt 不一致")
        if cycle.get("entry_level") != attempt.get("level"):
            errors.append(f"{label} entry_level 与 origin attempt 不一致")
        try:
            expected_d0 = parse_datetime(attempt.get("started_at"), "started_at").astimezone(project_timezone()).date().isoformat()
            if cycle.get("d0") != expected_d0:
                errors.append(f"{label} d0 与 origin attempt 日期不一致")
        except (HarnessError, TypeError):
            pass
        if cycle.get("frozen_at") != run.get("frozen_at"):
            errors.append(f"{label} frozen_at 必须与 run 冻结时间一致")
        if cycle.get("created_at") != cycle.get("frozen_at"):
            errors.append(f"{label} cycle 必须在冻结事务中同时创建")

    for attempt_id, matching in cycles_by_attempt.items():
        if len(matching) > 1:
            errors.append(f"{attempt_id} 存在重复复测周期")

    for run in typed_records["run"]:
        if run.get("status") != "frozen" or not isinstance(run.get("id"), str):
            if isinstance(run.get("id"), str) and cycles_by_run.get(run["id"]):
                errors.append(f"{run['id']} open 运行不得已有 cycle")
            continue
        run_id = run["id"]
        raw_required = run.get("required_question_ids")
        expected_questions = (
            [item for item in raw_required if isinstance(item, str)]
            if isinstance(raw_required, list)
            else []
        )
        if isinstance(run.get("chosen_question_id"), str):
            expected_questions.append(run["chosen_question_id"])
        actual_questions = [
            question
            for (matching_run, question), matches in attempts_by_run_question.items()
            if matching_run == run_id and matches
        ]
        if sorted(actual_questions, key=_natural_key) != sorted(expected_questions, key=_natural_key):
            errors.append(f"{run_id} frozen 运行的 attempt 集合与冻结分母不一致")
        attempts = [
            matches[0]
            for (matching_run, _), matches in attempts_by_run_question.items()
            if matching_run == run_id and len(matches) == 1
        ]
        rank = {f"L{number}": number for number in range(4)}
        eligible = [
            attempt
            for attempt in attempts
            if isinstance(attempt.get("attempt_kind"), str)
            and attempt.get("attempt_kind") in {"initial", "practice"}
            and isinstance(attempt.get("level"), str)
            and attempt.get("level") in WEAK_LEVELS
        ]
        eligible.sort(
            key=lambda attempt: (
                rank[str(attempt.get("level"))],
                _natural_key(str(attempt.get("question_id"))),
                str(attempt.get("id")),
            )
        )
        limit = run.get("short_cycle_limit") if _is_int(run.get("short_cycle_limit")) else 0
        short_ids = {str(attempt.get("id")) for attempt in eligible[:limit]}
        expected_ids = {str(attempt.get("id")) for attempt in eligible}
        actual_ids = {str(cycle.get("origin_attempt_id")) for cycle in cycles_by_run.get(run_id, [])}
        if actual_ids != expected_ids:
            errors.append(f"{run_id} cycle 集合与 L0—L3 合格 attempt 集合不一致")
        for cycle in cycles_by_run.get(run_id, []):
            expected_inclusion = cycle.get("origin_attempt_id") in short_ids
            if cycle.get("d1_included") is not expected_inclusion or cycle.get("d3_included") is not expected_inclusion:
                errors.append(f"{cycle.get('id')} D+1/D+3 入组不符合 L0→L3、题号排序与上限")

    retest_key_counts: Counter[tuple[str, str, str]] = Counter()
    retests_by_cycle_stage: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for retest in typed_records["retest"]:
        label = record_labels[id(retest)]
        raw_cycle_id = retest.get("cycle_id")
        cycle = (
            record_map.get(raw_cycle_id)
            if isinstance(raw_cycle_id, str)
            else None
        )
        if not isinstance(cycle, dict) or cycle.get("record_type") != "cycle":
            errors.append(f"{label}引用不存在的 cycle：{retest.get('cycle_id')}")
            continue
        stage = retest.get("stage")
        outcome = retest.get("outcome")
        if isinstance(stage, str) and isinstance(outcome, str):
            retest_key_counts[(str(cycle.get("id")), stage, outcome)] += 1
            retests_by_cycle_stage[(str(cycle.get("id")), stage)].append(retest)
        included = stage == "D+7" or (
            stage == "D+1" and cycle.get("d1_included") is True
        ) or (stage == "D+3" and cycle.get("d3_included") is True)
        if isinstance(stage, str) and stage in RETEST_STAGES and not included:
            errors.append(f"{label}引用未入组的 {stage}")
        due_field = (
            {"D+1": "d1_due", "D+3": "d3_due", "D+7": "d7_due"}.get(stage)
            if isinstance(stage, str)
            else None
        )
        due = None
        if due_field:
            try:
                due = parse_date(cycle.get(due_field), due_field)
            except (HarnessError, TypeError):
                pass
        created = None
        try:
            created = parse_datetime(retest.get("created_at"), "created_at")
        except (HarnessError, TypeError):
            pass
        if outcome == "missing" and due is not None and created is not None:
            if created.astimezone(project_timezone()).date() < due:
                errors.append(f"{label} missing 不得在到期日之前登记")
        if outcome == "completed":
            started = None
            try:
                started = parse_datetime(retest.get("started_at"), "started_at")
            except (HarnessError, TypeError):
                pass
            if due is not None and started is not None and started.astimezone(project_timezone()).date() < due:
                errors.append(f"{label} completed 复测不得早于冻结到期日")

    for key, count in retest_key_counts.items():
        if count > 1:
            errors.append(f"{key[0]} {key[1]} 存在重复 {key[2]} 结果")
    for (cycle_id, stage), matching in retests_by_cycle_stage.items():
        cycle = record_map.get(cycle_id)
        if not isinstance(cycle, dict):
            continue
        due_field = {"D+1": "d1_due", "D+3": "d3_due", "D+7": "d7_due"}.get(stage)
        try:
            due = parse_date(cycle.get(due_field), due_field) if due_field else None
        except (HarnessError, TypeError):
            due = None
        missing_records = [record for record in matching if record.get("outcome") == "missing"]
        if len(matching) > 2:
            errors.append(f"{cycle_id} {stage} 最多保留一条 missing 和一条 completed")
        for completed in (record for record in matching if record.get("outcome") == "completed"):
            try:
                actual = parse_datetime(completed.get("started_at"), "started_at").astimezone(project_timezone()).date()
                completed_created = parse_datetime(completed.get("created_at"), "created_at")
            except (HarnessError, TypeError):
                continue
            if due is not None and actual > due:
                preceding_missing = False
                for missing in missing_records:
                    try:
                        missing_created = parse_datetime(missing.get("created_at"), "created_at")
                    except (HarnessError, TypeError):
                        continue
                    if missing_created <= completed_created:
                        preceding_missing = True
                        break
                if not preceding_missing:
                    errors.append(f"{completed.get('id')} 迟做必须保留先行 missing 记录")
            elif due is not None and actual == due and missing_records:
                errors.append(
                    f"{completed.get('id')} 按期完成不得与 missing 同时存在"
                )

    for recall in typed_records["recall"]:
        label = record_labels[id(recall)]
        try:
            recall_date = parse_date(recall.get("recall_date"), "recall_date")
            created = parse_datetime(recall.get("created_at"), "created_at")
            if created.astimezone(project_timezone()).date() < recall_date:
                errors.append(f"{label} created_at 不得早于 recall_date")
        except (HarnessError, TypeError):
            pass

    for review in typed_records["review"]:
        label = record_labels[id(review)]
        raw_target_id = review.get("target_record_id")
        target = (
            record_map.get(raw_target_id)
            if isinstance(raw_target_id, str)
            else None
        )
        if not isinstance(target, dict) or target.get("record_type") not in {
            "attempt",
            "retest",
        }:
            errors.append(
                f"{label}引用不存在的 ATT/RET："
                f"{review.get('target_record_id')}"
            )
            continue
        if target.get("record_type") == "retest" and target.get("outcome") != "completed":
            errors.append(f"{label} 只能核验 completed RET")
            continue
        try:
            reviewed = parse_datetime(review.get("reviewed_at"), "reviewed_at")
            ended = parse_datetime(target.get("ended_at"), "ended_at")
            created = parse_datetime(review.get("created_at"), "created_at")
            if reviewed < ended:
                errors.append(f"{label} reviewed_at 不得早于目标 ended_at")
            if created < reviewed:
                errors.append(f"{label} created_at 不得早于 reviewed_at")
        except (HarnessError, TypeError):
            pass

    return errors
