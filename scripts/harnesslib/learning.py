from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone, tzinfo
from typing import Any, Iterable, Mapping, Sequence


LEVELS_E = frozenset({"L1", "L2", "L3", "L4"})
LEVELS_S = frozenset({"L3", "L4"})
STATE_ORDER = ("N", "R", "E", "S")
STAGE_FIELDS = (
    ("D+1", "d1_included", "d1_due"),
    ("D+3", "d3_included", "d3_due"),
    ("D+7", None, "d7_due"),
)
RETEST_COUNT_FIELDS = (
    "due",
    "on_time",
    "missing",
    "late",
    "overdue",
    "today",
)


def _require_as_of(as_of: date) -> None:
    if not isinstance(as_of, date) or isinstance(as_of, datetime):
        raise TypeError("as_of must be a datetime.date")


def _require_report_timezone(report_timezone: tzinfo) -> None:
    if not isinstance(report_timezone, tzinfo):
        raise TypeError("report_timezone must be datetime.tzinfo")


def _parse_date(value: Any, report_timezone: tzinfo) -> date | None:
    if isinstance(value, datetime):
        return (
            value.astimezone(report_timezone).date()
            if value.tzinfo is not None
            else value.date()
        )
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value:
        return None
    try:
        if "T" in value or " " in value:
            parsed = datetime.fromisoformat(value)
            return (
                parsed.astimezone(report_timezone).date()
                if parsed.tzinfo is not None
                else parsed.date()
            )
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_moment(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str) and value:
        try:
            if "T" in value or " " in value:
                parsed = datetime.fromisoformat(value)
            else:
                parsed = datetime.combine(
                    date.fromisoformat(value), datetime.min.time()
                )
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _first_value(record: Mapping[str, Any], fields: Sequence[str]) -> Any:
    for field in fields:
        value = record.get(field)
        if value is not None:
            return value
    return None


def _effective_date(
    record: Mapping[str, Any],
    report_timezone: tzinfo,
) -> date | None:
    return _parse_date(
        _first_value(
            record,
            (
                "started_at",
                "completed_at",
                "reviewed_at",
                "recorded_at",
                "recall_date",
                "date",
                "created_at",
            ),
        ),
        report_timezone,
    )


def _identifier_sort_key(value: Any) -> tuple[str, int, str]:
    text = str(value)
    prefix, separator, suffix = text.rpartition("-")
    if separator and suffix.isascii() and suffix.isdigit():
        return prefix, int(suffix), ""
    return text, -1, text


def _review_sort_key(
    record: Mapping[str, Any],
) -> tuple[datetime, datetime, tuple[str, int, str]]:
    fallback = datetime.min.replace(tzinfo=timezone.utc)
    reviewed_at = _parse_moment(
        _first_value(
            record,
            ("reviewed_at", "completed_at", "date", "created_at"),
        )
    ) or fallback
    created_at = _parse_moment(record.get("created_at")) or reviewed_at
    return reviewed_at, created_at, _identifier_sort_key(record.get("id", ""))


def _visible(
    record: Mapping[str, Any],
    as_of: date,
    report_timezone: tzinfo,
) -> bool:
    effective = _effective_date(record, report_timezone)
    return effective is None or effective <= as_of


def _atom_ids(record: Mapping[str, Any]) -> tuple[str, ...]:
    raw = record.get("atom_evidence", [])
    if isinstance(raw, Mapping):
        values: Iterable[Any] = raw.keys()
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        values = raw
    else:
        return ()

    identifiers: list[str] = []
    for value in values:
        if isinstance(value, str):
            identifier = value
        elif isinstance(value, Mapping):
            identifier = _first_value(value, ("atom_id", "id"))
        else:
            continue
        if isinstance(identifier, str) and identifier:
            identifiers.append(identifier)
    return tuple(dict.fromkeys(identifiers))


def _closed_unexposed(record: Mapping[str, Any]) -> bool:
    return (
        record.get("resource_mode") == "closed_book"
        and record.get("answer_exposure") == "none"
    )


def _completed(record: Mapping[str, Any]) -> bool:
    return (
        record.get("outcome") in {"completed", "complete"}
        or record.get("result") in {"completed", "complete"}
        or record.get("completion_status") in {"completed", "complete"}
        or record.get("completed") is True
    )


def _attempt_is_earned(
    record: Mapping[str, Any],
    records_by_id: Mapping[str, Mapping[str, Any]],
    as_of: date,
    report_timezone: tzinfo,
) -> bool:
    """Exclude drafts and open-book corrections from earned evidence."""
    if record.get("attempt_kind") == "open_book_correction":
        return False
    run_id = record.get("run_id")
    if not isinstance(run_id, str):
        # Pure projection fixtures may omit the container.  Production schema
        # validation requires it, so this branch does not admit invalid ledger
        # data through the repository gate.
        return True
    run = records_by_id.get(run_id)
    if not isinstance(run, Mapping) or run.get("status") != "frozen":
        return False
    if run.get("prior_exposure") in {"full", "unknown"}:
        return False
    frozen_date = _parse_date(run.get("frozen_at"), report_timezone)
    return frozen_date is not None and frozen_date <= as_of


def _normalized_stage(value: Any) -> str | None:
    normalized = str(value).strip().upper().replace(" ", "")
    aliases = {
        "D1": "D+1",
        "D+1": "D+1",
        "D3": "D+3",
        "D+3": "D+3",
        "D7": "D+7",
        "D+7": "D+7",
    }
    return aliases.get(normalized)


def _subject_sort_key(value: str) -> tuple[int, int | str]:
    try:
        return 0, int(value)
    except ValueError:
        return 1, value


def _review_target(record: Mapping[str, Any]) -> str | None:
    target = _first_value(
        record,
        ("target_record_id", "attempt_id", "target_attempt_id", "target_id"),
    )
    return target if isinstance(target, str) and target else None


def _review_verdict(record: Mapping[str, Any]) -> str | None:
    verdict = _first_value(
        record,
        ("verdict", "review_status", "status", "outcome"),
    )
    return verdict if isinstance(verdict, str) else None


def invalid_evidence_ids(
    learning_records: Sequence[Mapping[str, Any]],
    as_of: date,
    *,
    report_timezone: tzinfo,
) -> frozenset[str]:
    """Return attempts/retests whose latest visible review is contradicted.

    Reviews are ordered by their effective timestamp and then stable record ID,
    so input JSONL order cannot affect the result.  A later non-contradicted
    review makes the attempt effective again.
    """

    _require_as_of(as_of)
    _require_report_timezone(report_timezone)
    latest: dict[str, Mapping[str, Any]] = {}
    baseline_contradicted = {
        str(record["id"])
        for record in learning_records
        if record.get("record_type") in {"attempt", "retest"}
        and isinstance(record.get("id"), str)
        and _visible(record, as_of, report_timezone)
        and record.get("cross_check_status") == "contradicted"
    }
    for record in learning_records:
        if record.get("record_type") != "review" or not _visible(
            record,
            as_of,
            report_timezone,
        ):
            continue
        target = _review_target(record)
        if target is None:
            continue
        previous = latest.get(target)
        if previous is None or _review_sort_key(record) > _review_sort_key(
            previous
        ):
            latest[target] = record
    reviewed_contradicted = {
        target
        for target, review in latest.items()
        if _review_verdict(review) == "contradicted"
    }
    reviewed_effective = {
        target
        for target, review in latest.items()
        if _review_verdict(review) != "contradicted"
    }
    return frozenset(
        (baseline_contradicted | reviewed_contradicted) - reviewed_effective
    )


def _atom_catalog(
    syllabus_atoms: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, str], dict[str, list[str]]]:
    atom_subject: dict[str, str] = {}
    subject_atoms: dict[str, list[str]] = defaultdict(list)
    for atom in syllabus_atoms:
        identifier = atom.get("id")
        subject = atom.get("subject_code")
        if not isinstance(identifier, str) or not isinstance(subject, str):
            continue
        atom_subject[identifier] = subject
        subject_atoms[subject].append(identifier)
    return atom_subject, {
        subject: sorted(set(identifiers))
        for subject, identifiers in sorted(
            subject_atoms.items(), key=lambda item: _subject_sort_key(item[0])
        )
    }


def derive_atom_states(
    learning_records: Sequence[Mapping[str, Any]],
    syllabus_atoms: Sequence[Mapping[str, Any]],
    as_of: date,
    *,
    report_timezone: tzinfo,
) -> dict[str, Any]:
    """Derive per-atom and per-subject N/R/E/S evidence states."""

    _require_as_of(as_of)
    _require_report_timezone(report_timezone)
    atom_subject, subject_atoms = _atom_catalog(syllabus_atoms)
    records_by_id = {
        str(record["id"]): record
        for record in learning_records
        if isinstance(record.get("id"), str)
    }
    invalid = invalid_evidence_ids(
        learning_records,
        as_of,
        report_timezone=report_timezone,
    )
    states = {identifier: "N" for identifier in atom_subject}

    for record in learning_records:
        if not _visible(record, as_of, report_timezone):
            continue
        record_type = record.get("record_type")
        identifier = record.get("id")
        level = record.get("level")
        target_state: str | None = None
        if (
            record_type == "recall"
            and _completed(record)
            and _closed_unexposed(record)
        ):
            target_state = "R"
        elif (
            record_type == "attempt"
            and isinstance(identifier, str)
            and identifier not in invalid
            and _attempt_is_earned(
                record,
                records_by_id,
                as_of,
                report_timezone,
            )
            and level in LEVELS_E
            and _closed_unexposed(record)
        ):
            target_state = "E"
        elif (
            record_type == "retest"
            and isinstance(identifier, str)
            and identifier not in invalid
            and _normalized_stage(record.get("stage")) == "D+7"
            and record.get("outcome") == "completed"
            and level in LEVELS_S
            and _closed_unexposed(record)
            and record.get("cross_check_status") != "contradicted"
        ):
            target_state = "S"
        if target_state is None:
            continue
        for atom_id in _atom_ids(record):
            if atom_id not in states:
                continue
            if STATE_ORDER.index(target_state) > STATE_ORDER.index(
                states[atom_id]
            ):
                states[atom_id] = target_state

    by_subject: dict[str, dict[str, int]] = {}
    for subject, atom_ids in subject_atoms.items():
        counts = {state: 0 for state in STATE_ORDER}
        for atom_id in atom_ids:
            counts[states[atom_id]] += 1
        by_subject[subject] = {"total": len(atom_ids), **counts}
    return {
        "by_atom": dict(sorted(states.items())),
        "by_subject": by_subject,
    }


def _record_subject(
    record: Mapping[str, Any],
    *,
    records_by_id: Mapping[str, Mapping[str, Any]],
    atom_subject: Mapping[str, str],
    seen: frozenset[str] = frozenset(),
) -> str | None:
    explicit = record.get("subject_code")
    if isinstance(explicit, str) and explicit:
        return explicit

    record_id = record.get("id")
    if isinstance(record_id, str):
        if record_id in seen:
            return None
        seen = seen | {record_id}
    for link_field in (
        "attempt_id",
        "origin_attempt_id",
        "run_id",
        "cycle_id",
    ):
        linked_id = record.get(link_field)
        if isinstance(linked_id, str) and linked_id in records_by_id:
            subject = _record_subject(
                records_by_id[linked_id],
                records_by_id=records_by_id,
                atom_subject=atom_subject,
                seen=seen,
            )
            if subject is not None:
                return subject

    subjects = {
        atom_subject[atom_id]
        for atom_id in _atom_ids(record)
        if atom_id in atom_subject
    }
    return next(iter(subjects)) if len(subjects) == 1 else None


def _empty_retest_counts() -> dict[str, int]:
    return {field: 0 for field in RETEST_COUNT_FIELDS}


def derive_retest_counts(
    learning_records: Sequence[Mapping[str, Any]],
    syllabus_atoms: Sequence[Mapping[str, Any]],
    as_of: date,
    *,
    report_timezone: tzinfo,
) -> dict[str, Any]:
    """Derive frozen retest-obligation counts without changing the ledger.

    A late completion never erases the missed-deadline count.  D+1 and D+3
    obligations exist only when their cycle inclusion flag is true; D+7 is
    always included when it has a due date.
    """

    _require_as_of(as_of)
    _require_report_timezone(report_timezone)
    atom_subject, subject_atoms = _atom_catalog(syllabus_atoms)
    records_by_id = {
        str(record["id"]): record
        for record in learning_records
        if isinstance(record.get("id"), str)
    }
    subjects = set(subject_atoms)
    cycles: list[tuple[Mapping[str, Any], str]] = []
    for record in learning_records:
        if record.get("record_type") != "cycle" or not _visible(
            record,
            as_of,
            report_timezone,
        ):
            continue
        subject = _record_subject(
            record,
            records_by_id=records_by_id,
            atom_subject=atom_subject,
        )
        if subject is None:
            continue
        subjects.add(subject)
        cycles.append((record, subject))

    by_subject_stage: dict[str, dict[str, dict[str, int]]] = {
        subject: {
            stage: _empty_retest_counts()
            for stage, _, _ in STAGE_FIELDS
        }
        for subject in sorted(subjects, key=_subject_sort_key)
    }
    retests_by_cycle_stage: dict[tuple[str, str], list[Mapping[str, Any]]] = (
        defaultdict(list)
    )
    for record in learning_records:
        if record.get("record_type") != "retest":
            continue
        cycle_id = record.get("cycle_id")
        stage = _normalized_stage(record.get("stage"))
        if isinstance(cycle_id, str) and stage is not None:
            retests_by_cycle_stage[(cycle_id, stage)].append(record)

    for cycle, subject in cycles:
        cycle_id = cycle.get("id")
        if not isinstance(cycle_id, str):
            continue
        for stage, inclusion_field, due_field in STAGE_FIELDS:
            if (
                inclusion_field is not None
                and cycle.get(inclusion_field) is not True
            ):
                continue
            due_date = _parse_date(cycle.get(due_field), report_timezone)
            if due_date is None or due_date > as_of:
                continue
            counts = by_subject_stage[subject][stage]
            counts["due"] += 1
            results = retests_by_cycle_stage.get((cycle_id, stage), [])
            completed_dates = sorted(
                result_date
                for result in results
                if result.get("outcome") == "completed"
                and (
                    result_date := _parse_date(
                        result.get("started_at"),
                        report_timezone,
                    )
                )
                is not None
                and result_date <= as_of
            )
            on_time = any(
                result_date <= due_date for result_date in completed_dates
            )
            late = not on_time and any(
                result_date > due_date for result_date in completed_dates
            )
            explicit_missing = any(
                result.get("outcome") == "missing"
                and (
                    (
                        record_date := _effective_date(
                            result,
                            report_timezone,
                        )
                    )
                    is None
                    or record_date <= as_of
                )
                for result in results
            )
            missing = explicit_missing or (due_date < as_of and not on_time)
            today_open = (
                due_date == as_of and not on_time and not explicit_missing
            )

            if on_time:
                counts["on_time"] += 1
            if missing:
                counts["missing"] += 1
            if late:
                counts["late"] += 1
            if due_date < as_of and missing and not late:
                counts["overdue"] += 1
            if today_open:
                counts["today"] += 1

    by_subject: dict[str, dict[str, int]] = {}
    for subject, stages in by_subject_stage.items():
        total = _empty_retest_counts()
        for counts in stages.values():
            for field in RETEST_COUNT_FIELDS:
                total[field] += counts[field]
        by_subject[subject] = total
    return {
        "by_subject": by_subject,
        "by_subject_stage": by_subject_stage,
    }


def derive_error_pair_counts(
    learning_records: Sequence[Mapping[str, Any]],
    syllabus_atoms: Sequence[Mapping[str, Any]],
    as_of: date,
    *,
    report_timezone: tzinfo,
) -> dict[str, dict[str, Any]]:
    """Count ordered primary/secondary error pairs by subject."""

    _require_as_of(as_of)
    _require_report_timezone(report_timezone)
    atom_subject, subject_atoms = _atom_catalog(syllabus_atoms)
    records_by_id = {
        str(record["id"]): record
        for record in learning_records
        if isinstance(record.get("id"), str)
    }
    invalid = invalid_evidence_ids(
        learning_records,
        as_of,
        report_timezone=report_timezone,
    )
    grouped: dict[str, dict[tuple[str, str | None], set[str]]] = defaultdict(
        lambda: defaultdict(set)
    )
    subjects = set(subject_atoms)
    for record in learning_records:
        record_type = record.get("record_type")
        if record_type not in {"attempt", "retest"} or not _visible(
            record,
            as_of,
            report_timezone,
        ):
            continue
        record_id = record.get("id")
        if not isinstance(record_id, str):
            continue
        if record_type == "attempt" and record_id in invalid:
            continue
        if record_type == "attempt" and not _attempt_is_earned(
            record,
            records_by_id,
            as_of,
            report_timezone,
        ):
            continue
        if record_type == "retest" and record.get("outcome") != "completed":
            continue
        if record_type == "retest" and record_id in invalid:
            continue
        if (
            record_type == "retest"
            and record.get("cross_check_status") == "contradicted"
        ):
            continue
        primary = _first_value(record, ("primary_error", "primary_cause"))
        secondary = _first_value(record, ("secondary_error", "secondary_cause"))
        if not isinstance(primary, str) or not primary:
            continue
        if not isinstance(secondary, str) or not secondary:
            secondary = None
        subject = _record_subject(
            record,
            records_by_id=records_by_id,
            atom_subject=atom_subject,
        )
        if subject is None:
            continue
        subjects.add(subject)
        grouped[subject][(primary, secondary)].add(record_id)

    output: dict[str, dict[str, Any]] = {}
    for subject in sorted(subjects, key=_subject_sort_key):
        pairs = [
            {
                "primary": primary,
                "secondary": secondary,
                "count": len(record_ids),
                "record_ids": sorted(record_ids),
            }
            for (primary, secondary), record_ids in grouped[subject].items()
        ]
        pairs.sort(
            key=lambda item: (
                -item["count"],
                item["primary"],
                item["secondary"] or "",
                item["record_ids"],
            )
        )
        output[subject] = {
            "denominator": sum(item["count"] for item in pairs),
            "pairs": pairs,
        }
    return output


def derive_learning_report(
    learning_records: Sequence[Mapping[str, Any]],
    syllabus_atoms: Sequence[Mapping[str, Any]],
    as_of: date,
    *,
    report_timezone: tzinfo,
) -> dict[str, Any]:
    """Return every deterministic learning-report projection in one object."""

    _require_as_of(as_of)
    _require_report_timezone(report_timezone)
    return {
        "as_of": as_of.isoformat(),
        "invalid_record_ids": sorted(
            invalid_evidence_ids(
                learning_records,
                as_of,
                report_timezone=report_timezone,
            )
        ),
        "atom_states": derive_atom_states(
            learning_records,
            syllabus_atoms,
            as_of,
            report_timezone=report_timezone,
        ),
        "retests": derive_retest_counts(
            learning_records,
            syllabus_atoms,
            as_of,
            report_timezone=report_timezone,
        ),
        "error_pairs": derive_error_pair_counts(
            learning_records,
            syllabus_atoms,
            as_of,
            report_timezone=report_timezone,
        ),
    }
