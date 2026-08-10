from __future__ import annotations

import copy
import sys
import unittest
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from harnesslib.validators.learning import learning_record_validation_errors


CURRENT = datetime.fromisoformat("2026-07-20T12:00:00+08:00")
ATOMS = [
    {"id": "ATOM-A-01", "subject_code": "subject-a"},
    {"id": "ATOM-A-02", "subject_code": "subject-a"},
]
SOURCES = {
    "SRC-0001": {"kind": "official", "status": "verified"},
    "SRC-0002": {"kind": "secondary", "status": "verified"},
}


def atom_evidence(atom_id: str = "ATOM-A-01") -> list[dict[str, str]]:
    return [{"atom_id": atom_id, "evidence_scope": "本题中实际写出的步骤"}]


def run_record() -> dict[str, object]:
    return {
        "id": "RUN-0001",
        "record_type": "run",
        "subject_code": "subject-a",
        "material_id": "SRC-0001",
        "run_kind": "diagnostic",
        "run_date": "2026-07-01",
        "started_at": "2026-07-01T08:00:00+08:00",
        "ended_at": "2026-07-01T11:00:00+08:00",
        "planned_seconds": 10800,
        "continuous": True,
        "resource_mode": "closed_book",
        "prior_exposure": "none",
        "exposure_note": None,
        "required_question_ids": ["Q01", "Q02"],
        "choice_question_ids": ["Q08", "Q09"],
        "chosen_question_id": "Q08",
        "short_cycle_limit": 2,
        "status": "frozen",
        "created_at": "2026-07-01T11:01:00+08:00",
        "frozen_at": "2026-07-01T11:05:00+08:00",
        "backfill_reason": None,
    }


def attempt_record(
    identifier: str,
    question_id: str,
    level: str,
    started_at: str,
    ended_at: str,
    net_seconds: int,
    *,
    atom_id: str = "ATOM-A-01",
) -> dict[str, object]:
    weak = level != "L4"
    return {
        "id": identifier,
        "record_type": "attempt",
        "run_id": "RUN-0001",
        "question_id": question_id,
        "attempt_kind": "initial",
        "started_at": started_at,
        "ended_at": ended_at,
        "paused_seconds": 0,
        "net_seconds": net_seconds,
        "resource_mode": "closed_book",
        "answer_exposure": "none",
        "exposure_note": None,
        "level": level,
        "primary_error": "K" if weak else None,
        "secondary_error": None,
        "breakpoint": "第一个无法独立推进的关键步" if weak else None,
        "next_action": "闭卷重做并核对条件",
        "atom_evidence": atom_evidence(atom_id),
        "cross_check_status": "not_required" if weak else "pending",
        "created_at": "2026-07-01T11:02:00+08:00",
    }


def cycle_record(
    identifier: str,
    attempt_id: str,
    question_id: str,
    level: str,
) -> dict[str, object]:
    return {
        "id": identifier,
        "record_type": "cycle",
        "run_id": "RUN-0001",
        "origin_attempt_id": attempt_id,
        "subject_code": "subject-a",
        "question_id": question_id,
        "d0": "2026-07-01",
        "entry_level": level,
        "d1_included": True,
        "d1_due": "2026-07-02",
        "d3_included": True,
        "d3_due": "2026-07-04",
        "d7_due": "2026-07-08",
        "frozen_at": "2026-07-01T11:05:00+08:00",
        "created_at": "2026-07-01T11:05:00+08:00",
    }


def completed_retest(
    identifier: str,
    cycle_id: str,
    started_at: str,
    ended_at: str,
    created_at: str,
) -> dict[str, object]:
    return {
        "id": identifier,
        "record_type": "retest",
        "cycle_id": cycle_id,
        "stage": "D+1",
        "outcome": "completed",
        "started_at": started_at,
        "ended_at": ended_at,
        "paused_seconds": 0,
        "net_seconds": 600,
        "resource_mode": "closed_book",
        "answer_exposure": "none",
        "exposure_note": None,
        "level": "L3",
        "primary_error": "C",
        "secondary_error": None,
        "breakpoint": "证明的充分性步骤",
        "next_action": "D+3 再次闭卷复测",
        "atom_evidence": atom_evidence(),
        "cross_check_status": "not_required",
        "created_at": created_at,
    }


def missing_retest(identifier: str, cycle_id: str) -> dict[str, object]:
    return {
        "id": identifier,
        "record_type": "retest",
        "cycle_id": cycle_id,
        "stage": "D+1",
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
        "created_at": "2026-07-02T23:59:00+08:00",
    }


def valid_records() -> list[dict[str, object]]:
    return [
        run_record(),
        attempt_record(
            "ATT-0001",
            "Q01",
            "L0",
            "2026-07-01T08:00:00+08:00",
            "2026-07-01T08:30:00+08:00",
            1800,
        ),
        attempt_record(
            "ATT-0002",
            "Q02",
            "L2",
            "2026-07-01T08:30:00+08:00",
            "2026-07-01T09:30:00+08:00",
            3600,
            atom_id="ATOM-A-02",
        ),
        attempt_record(
            "ATT-0003",
            "Q08",
            "L4",
            "2026-07-01T09:30:00+08:00",
            "2026-07-01T10:30:00+08:00",
            3600,
        ),
        cycle_record("CYC-0001", "ATT-0001", "Q01", "L0"),
        cycle_record("CYC-0002", "ATT-0002", "Q02", "L2"),
        completed_retest(
            "RET-0001",
            "CYC-0001",
            "2026-07-02T08:00:00+08:00",
            "2026-07-02T08:10:00+08:00",
            "2026-07-02T08:11:00+08:00",
        ),
        missing_retest("RET-0002", "CYC-0002"),
        completed_retest(
            "RET-0003",
            "CYC-0002",
            "2026-07-03T08:00:00+08:00",
            "2026-07-03T08:10:00+08:00",
            "2026-07-03T08:11:00+08:00",
        ),
        {
            "id": "RCL-0001",
            "record_type": "recall",
            "subject_code": "subject-a",
            "material_id": "SRC-0001",
            "prompt_id": "DEF-01",
            "recall_date": "2026-07-05",
            "resource_mode": "closed_book",
            "answer_exposure": "none",
            "exposure_note": None,
            "result": "complete",
            "atom_evidence": atom_evidence(),
            "next_action": "七天后再回忆",
            "created_at": "2026-07-05T09:00:00+08:00",
        },
        {
            "id": "REV-0001",
            "record_type": "review",
            "target_record_id": "ATT-0003",
            "status": "corroborated",
            "method": "official",
            "source_id": "SRC-0001",
            "reviewed_at": "2026-07-02T09:00:00+08:00",
            "note": "按官方参考答案核对关键等式",
            "created_at": "2026-07-02T09:01:00+08:00",
        },
    ]


def validate(records: object) -> list[str]:
    return learning_record_validation_errors(
        records,
        ATOMS,
        SOURCES,
        current_time=CURRENT,
    )


class LearningSchemaTests(unittest.TestCase):
    def test_empty_ledger_is_valid(self) -> None:
        self.assertEqual(validate([]), [])

    def test_valid_frozen_choice_flow_with_late_retest_is_valid(self) -> None:
        self.assertEqual(validate(valid_records()), [])

    def test_unknown_record_and_atom_evidence_fields_are_rejected(self) -> None:
        records = valid_records()
        records[1]["unexpected"] = True
        records[1]["atom_evidence"][0]["unexpected"] = True  # type: ignore[index]
        errors = validate(records)
        self.assertTrue(any("未知字段" in error for error in errors), errors)

    def test_future_timestamps_and_dates_are_rejected(self) -> None:
        records = valid_records()
        records[0]["frozen_at"] = "2026-07-21T11:05:00+08:00"
        records[9]["recall_date"] = "2026-07-21"
        errors = validate(records)
        self.assertTrue(any("frozen_at 不能晚于当前时间" in error for error in errors), errors)
        self.assertTrue(any("recall_date 不能晚于今天" in error for error in errors), errors)

    def test_unchosen_question_cannot_be_recorded(self) -> None:
        records = valid_records()
        extra = attempt_record(
            "ATT-0004",
            "Q09",
            "L4",
            "2026-07-01T10:30:00+08:00",
            "2026-07-01T10:40:00+08:00",
            600,
        )
        records.append(extra)
        errors = validate(records)
        self.assertTrue(any("不在运行的冻结作答分母中" in error for error in errors), errors)
        self.assertTrue(any("attempt 集合与冻结分母不一致" in error for error in errors), errors)

    def test_malformed_cycle_due_and_short_group_are_rejected(self) -> None:
        records = valid_records()
        records[4]["d1_due"] = "2026-07-03"
        records[4]["d1_included"] = False
        records[4]["d3_included"] = False
        errors = validate(records)
        self.assertTrue(any("d1_due 必须等于 D0+1" in error for error in errors), errors)
        self.assertTrue(any("入组不符合" in error for error in errors), errors)

    def test_malformed_answer_types_return_errors_instead_of_crashing(self) -> None:
        for malformed in ([], {}):
            with self.subTest(malformed=malformed):
                records = valid_records()
                records[1]["level"] = malformed
                errors = validate(records)
                self.assertIsInstance(errors, list)
                self.assertTrue(any("level 无效" in error for error in errors), errors)

    def test_oversized_learning_identifier_is_rejected_without_crashing(self) -> None:
        records = valid_records()
        records[-2]["id"] = f"RCL-{'9' * 5000}"
        errors = validate(records)
        self.assertTrue(any("ID 格式与 record_type 不匹配" in error for error in errors), errors)
        self.assertLess(max(map(len, errors)), 200)

    def test_continuous_run_rejects_overlapping_attempt_intervals(self) -> None:
        records = valid_records()
        records[2]["started_at"] = "2026-07-01T08:15:00+08:00"
        records[2]["ended_at"] = "2026-07-01T09:15:00+08:00"
        errors = validate(records)
        self.assertTrue(any("作答时段重叠" in error for error in errors), errors)

    def test_short_cycle_limit_and_l4_review_baseline_cannot_be_bypassed(self) -> None:
        records = valid_records()
        records[0]["short_cycle_limit"] = 0
        records[3]["cross_check_status"] = "corroborated"
        errors = validate(records)
        self.assertTrue(any("必须固定为 2" in error for error in errors), errors)
        self.assertTrue(any("原始交叉核验状态必须为 pending" in error for error in errors), errors)

    def test_nontrivial_evidence_requires_positive_net_time(self) -> None:
        records = valid_records()
        records[3]["ended_at"] = records[3]["started_at"]
        records[3]["net_seconds"] = 0
        errors = validate(records)
        self.assertTrue(any("L1—L4 的 net_seconds 必须为正整数" in error for error in errors), errors)

    def test_completed_retest_can_receive_append_only_review(self) -> None:
        records = valid_records()
        records.append(
            {
                "id": "REV-0002",
                "record_type": "review",
                "target_record_id": "RET-0001",
                "status": "contradicted",
                "method": "independent_rework",
                "source_id": None,
                "reviewed_at": "2026-07-02T09:10:00+08:00",
                "note": "独立重做发现原复测的关键等式不成立",
                "created_at": "2026-07-02T09:11:00+08:00",
            }
        )
        self.assertEqual(validate(records), [])

    def test_delayed_freeze_requires_explicit_backfill_reason(self) -> None:
        records = valid_records()
        records[0]["frozen_at"] = "2026-07-02T00:01:00+08:00"
        for record in records:
            if record.get("record_type") == "cycle":
                record["frozen_at"] = "2026-07-02T00:01:00+08:00"
                record["created_at"] = "2026-07-02T00:01:00+08:00"
        errors = validate(records)
        self.assertTrue(any("必须填写 backfill_reason" in error for error in errors), errors)

    def test_late_completion_requires_missing_and_early_is_rejected(self) -> None:
        records = [
            record
            for record in valid_records()
            if record.get("id") != "RET-0002"
        ]
        errors = validate(records)
        self.assertTrue(any("迟做必须保留先行 missing" in error for error in errors), errors)

        early = copy.deepcopy(valid_records())
        early_retest = early[6]
        early_retest["started_at"] = "2026-07-01T12:00:00+08:00"
        early_retest["ended_at"] = "2026-07-01T12:10:00+08:00"
        early_retest["created_at"] = "2026-07-01T12:11:00+08:00"
        errors = validate(early)
        self.assertTrue(any("复测不得早于冻结到期日" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
