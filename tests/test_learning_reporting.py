import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from harnesslib import learning
from harnesslib.domain import render_learning_status


SUBJECT_A = "subject-a"
SUBJECT_B = "subject-b"
REPORT_TZ = ZoneInfo("Asia/Shanghai")
ATOMS = [
    {"id": "A-01", "subject_code": SUBJECT_A},
    {"id": "A-02", "subject_code": SUBJECT_A},
    {"id": "B-01", "subject_code": SUBJECT_B},
    {"id": "B-02", "subject_code": SUBJECT_B},
]


def closed_record(**overrides):
    record = {
        "resource_mode": "closed_book",
        "answer_exposure": "none",
    }
    record.update(overrides)
    return record


class LearningReportingTests(unittest.TestCase):
    def state_records(self):
        return [
            closed_record(
                id="REC-0001",
                record_type="recall",
                result="complete",
                recall_date="2026-07-01",
                atom_evidence=["A-01"],
            ),
            closed_record(
                id="ATT-0001",
                record_type="attempt",
                level="L2",
                atom_evidence=["A-01"],
                primary_error="M",
                secondary_error="P",
                started_at="2026-07-02T08:00:00+08:00",
            ),
            {
                "id": "REV-0001",
                "record_type": "review",
                "target_record_id": "ATT-0001",
                "status": "corroborated",
                "reviewed_at": "2026-07-03T08:00:00+08:00",
            },
            {
                "id": "REV-0002",
                "record_type": "review",
                "target_record_id": "ATT-0001",
                "status": "contradicted",
                "reviewed_at": "2026-07-04T08:00:00+08:00",
            },
            {
                "id": "REV-0003",
                "record_type": "review",
                "target_record_id": "ATT-0001",
                "status": "corroborated",
                "reviewed_at": "2026-07-09T08:00:00+08:00",
            },
            closed_record(
                id="ATT-0002",
                record_type="attempt",
                level="L0",
                atom_evidence=["A-02"],
                primary_error="K",
                secondary_error=None,
                started_at="2026-07-02T09:00:00+08:00",
            ),
            {
                "id": "ATT-0003",
                "record_type": "attempt",
                "level": "L4",
                "atom_evidence": ["B-01"],
                "primary_error": "C",
                "secondary_error": None,
                "resource_mode": "open_book",
                "answer_exposure": "none",
                "started_at": "2026-07-03T08:00:00+08:00",
            },
            closed_record(
                id="RET-0001",
                record_type="retest",
                stage="D+7",
                outcome="completed",
                level="L3",
                atom_evidence=["B-01"],
                started_at="2026-07-05T08:00:00+08:00",
            ),
            closed_record(
                id="RET-0002",
                record_type="retest",
                stage="D+1",
                outcome="completed",
                level="L4",
                atom_evidence=["A-02"],
                started_at="2026-07-05T09:00:00+08:00",
            ),
            closed_record(
                id="REC-0002",
                record_type="recall",
                result="partial",
                recall_date="2026-07-01",
                atom_evidence=["B-02"],
            ),
        ]

    def test_latest_visible_review_controls_attempt_validity(self):
        records = list(reversed(self.state_records()))

        self.assertEqual(
            learning.invalid_evidence_ids(
                records,
                date(2026, 7, 3),
                report_timezone=REPORT_TZ,
            ),
            frozenset(),
        )
        self.assertEqual(
            learning.invalid_evidence_ids(
                records,
                date(2026, 7, 5),
                report_timezone=REPORT_TZ,
            ),
            frozenset({"ATT-0001"}),
        )
        self.assertEqual(
            learning.invalid_evidence_ids(
                records,
                date(2026, 7, 10),
                report_timezone=REPORT_TZ,
            ),
            frozenset(),
        )

    def test_atom_states_use_only_qualifying_evidence(self):
        report = learning.derive_atom_states(
            self.state_records(),
            ATOMS,
            date(2026, 7, 5),
            report_timezone=REPORT_TZ,
        )

        self.assertEqual(
            report["by_atom"],
            {"A-01": "R", "A-02": "N", "B-01": "S", "B-02": "N"},
        )
        self.assertEqual(
            report["by_subject"][SUBJECT_A],
            {"total": 2, "N": 1, "R": 1, "E": 0, "S": 0},
        )
        self.assertEqual(
            report["by_subject"][SUBJECT_B],
            {"total": 2, "N": 1, "R": 0, "E": 0, "S": 1},
        )

        later = learning.derive_atom_states(
            self.state_records(),
            ATOMS,
            date(2026, 7, 10),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(later["by_atom"]["A-01"], "E")

    def test_atom_evidence_objects_are_supported_and_deduplicated(self):
        records = [
            closed_record(
                id="ATT-0099",
                record_type="attempt",
                level="L1",
                atom_evidence=[
                    {"atom_id": "A-01", "evidence_scope": "definition"},
                    {"atom_id": "A-01", "evidence_scope": "same atom"},
                    {"atom_id": "UNKNOWN", "evidence_scope": "ignored"},
                ],
                started_at="2026-07-01T08:00:00+08:00",
            )
        ]

        states = learning.derive_atom_states(
            records,
            ATOMS,
            date(2026, 7, 1),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(states["by_atom"]["A-01"], "E")
        self.assertEqual(states["by_subject"][SUBJECT_A]["E"], 1)

    def test_run_exposure_and_freeze_date_gate_earned_attempts(self):
        run = {
            "id": "RUN-EXPOSURE",
            "record_type": "run",
            "subject_code": SUBJECT_A,
            "status": "frozen",
            "prior_exposure": "full",
            "frozen_at": "2026-07-02T09:00:00+08:00",
        }
        attempt = closed_record(
            id="ATT-EXPOSURE",
            record_type="attempt",
            run_id="RUN-EXPOSURE",
            attempt_kind="initial",
            level="L2",
            atom_evidence=["A-01"],
            started_at="2026-07-01T08:00:00+08:00",
        )

        before_freeze = learning.derive_atom_states(
            [run, attempt],
            ATOMS,
            date(2026, 7, 1),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(before_freeze["by_atom"]["A-01"], "N")
        after_exposed_freeze = learning.derive_atom_states(
            [run, attempt],
            ATOMS,
            date(2026, 7, 3),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(after_exposed_freeze["by_atom"]["A-01"], "N")

        run["prior_exposure"] = "none"
        after_clean_freeze = learning.derive_atom_states(
            [run, attempt],
            ATOMS,
            date(2026, 7, 3),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(after_clean_freeze["by_atom"]["A-01"], "E")

    def test_time_values_use_the_project_timezone_at_midnight_boundaries(self):
        records = [
            {
                "id": "RUN-TZ",
                "record_type": "run",
                "subject_code": SUBJECT_A,
                "status": "frozen",
                "prior_exposure": "none",
                "frozen_at": "2026-07-01T18:00:00+00:00",
            },
            closed_record(
                id="ATT-TZ",
                record_type="attempt",
                run_id="RUN-TZ",
                attempt_kind="initial",
                level="L2",
                atom_evidence=["A-01"],
                started_at="2026-07-01T17:00:00+00:00",
            ),
        ]

        early = learning.derive_atom_states(
            records,
            ATOMS,
            date(2026, 7, 1),
            report_timezone=REPORT_TZ,
        )
        visible = learning.derive_atom_states(
            records,
            ATOMS,
            date(2026, 7, 2),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(early["by_atom"]["A-01"], "N")
        self.assertEqual(visible["by_atom"]["A-01"], "E")

    def retest_records(self):
        return [
            {"id": "RUN-0001", "record_type": "run", "subject_code": SUBJECT_A},
            closed_record(
                id="ATT-0101",
                record_type="attempt",
                run_id="RUN-0001",
                level="L1",
                atom_evidence=["A-01"],
                started_at="2026-07-01T08:00:00+08:00",
            ),
            {
                "id": "CYC-0001",
                "record_type": "cycle",
                "attempt_id": "ATT-0101",
                "d1_included": True,
                "d1_due": "2026-07-02",
                "d3_included": False,
                "d3_due": "2026-07-04",
                "d7_due": "2026-07-08",
            },
            {
                "id": "RET-0101",
                "record_type": "retest",
                "cycle_id": "CYC-0001",
                "stage": "D+1",
                "outcome": "missing",
                "started_at": None,
                "created_at": "2026-07-03T00:01:00+08:00",
            },
            closed_record(
                id="RET-0102",
                record_type="retest",
                cycle_id="CYC-0001",
                stage="D+1",
                outcome="completed",
                level="L2",
                atom_evidence=["A-01"],
                started_at="2026-07-04T08:00:00+08:00",
            ),
            closed_record(
                id="RET-IGNORED",
                record_type="retest",
                cycle_id="CYC-0001",
                stage="D+3",
                outcome="completed",
                level="L4",
                atom_evidence=["A-01"],
                started_at="2026-07-04T08:00:00+08:00",
            ),
            {
                "id": "CYC-0002",
                "record_type": "cycle",
                "attempt_id": "ATT-0101",
                "d1_included": True,
                "d1_due": "2026-07-01",
                "d3_included": False,
                "d3_due": "2026-07-03",
                "d7_due": "2026-07-07",
            },
            closed_record(
                id="RET-0201",
                record_type="retest",
                cycle_id="CYC-0002",
                stage="D+7",
                outcome="completed",
                level="L3",
                atom_evidence=["A-01"],
                started_at="2026-07-07T08:00:00+08:00",
            ),
            {
                "id": "CYC-0003",
                "record_type": "cycle",
                "attempt_id": "ATT-0101",
                "d1_included": False,
                "d1_due": "2026-07-02",
                "d3_included": True,
                "d3_due": "2026-07-08",
                "d7_due": "2026-07-20",
            },
            {
                "id": "RET-0301",
                "record_type": "retest",
                "cycle_id": "CYC-0003",
                "stage": "D+3",
                "outcome": "missing",
                "started_at": None,
                "created_at": "2026-07-08T23:59:00+08:00",
            },
            closed_record(
                id="RET-FUTURE",
                record_type="retest",
                cycle_id="CYC-0002",
                stage="D+1",
                outcome="completed",
                level="L3",
                atom_evidence=["A-01"],
                started_at="2026-07-09T08:00:00+08:00",
            ),
        ]

    def test_retest_counts_keep_frozen_denominators_and_late_missing(self):
        report = learning.derive_retest_counts(
            self.retest_records(),
            ATOMS,
            date(2026, 7, 8),
            report_timezone=REPORT_TZ,
        )
        subject = report["by_subject"][SUBJECT_A]
        self.assertEqual(
            subject,
            {
                "due": 5,
                "on_time": 1,
                "missing": 3,
                "late": 1,
                "overdue": 1,
                "today": 1,
            },
        )
        self.assertEqual(
            report["by_subject_stage"][SUBJECT_A]["D+1"],
            {
                "due": 2,
                "on_time": 0,
                "missing": 2,
                "late": 1,
                "overdue": 1,
                "today": 0,
            },
        )
        self.assertEqual(
            report["by_subject_stage"][SUBJECT_A]["D+3"]["due"], 1
        )
        self.assertEqual(
            report["by_subject_stage"][SUBJECT_A]["D+7"]["today"], 1
        )

    def test_retest_view_changes_only_at_the_explicit_as_of_boundary(self):
        report = learning.derive_retest_counts(
            self.retest_records(),
            ATOMS,
            date(2026, 7, 3),
            report_timezone=REPORT_TZ,
        )
        counts = report["by_subject_stage"][SUBJECT_A]["D+1"]
        self.assertEqual(counts["due"], 2)
        self.assertEqual(counts["missing"], 2)
        self.assertEqual(counts["late"], 0)
        self.assertEqual(counts["overdue"], 2)

    def test_future_created_cycle_is_not_visible_to_historical_reports(self):
        records = [
            {
                "id": "CYC-FUTURE",
                "record_type": "cycle",
                "subject_code": SUBJECT_A,
                "d1_included": True,
                "d1_due": "2026-07-02",
                "d3_included": False,
                "d3_due": "2026-07-04",
                "d7_due": "2026-07-20",
                "created_at": "2026-07-10T08:00:00+08:00",
            }
        ]

        hidden = learning.derive_retest_counts(
            records,
            ATOMS,
            date(2026, 7, 3),
            report_timezone=REPORT_TZ,
        )
        visible = learning.derive_retest_counts(
            records,
            ATOMS,
            date(2026, 7, 10),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(hidden["by_subject"][SUBJECT_A]["due"], 0)
        self.assertEqual(visible["by_subject"][SUBJECT_A]["due"], 1)

    def test_later_review_can_roll_d7_s_back_to_other_surviving_evidence(self):
        records = [
            closed_record(
                id="ATT-SUPPORT",
                record_type="attempt",
                level="L2",
                atom_evidence=["A-01"],
                started_at="2026-07-01T08:00:00+08:00",
            ),
            closed_record(
                id="RET-SUPPORT",
                record_type="retest",
                stage="D+7",
                outcome="completed",
                level="L3",
                atom_evidence=["A-01"],
                started_at="2026-07-08T08:00:00+08:00",
            ),
            {
                "id": "REV-RETEST",
                "record_type": "review",
                "target_record_id": "RET-SUPPORT",
                "status": "contradicted",
                "reviewed_at": "2026-07-09T08:00:00+08:00",
            },
        ]

        before = learning.derive_atom_states(
            records,
            ATOMS,
            date(2026, 7, 8),
            report_timezone=REPORT_TZ,
        )
        after = learning.derive_atom_states(
            records,
            ATOMS,
            date(2026, 7, 10),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(before["by_atom"]["A-01"], "S")
        self.assertEqual(after["by_atom"]["A-01"], "E")

    def test_same_timestamp_reviews_use_numeric_identifier_order(self):
        records = [
            {
                "id": "ATT-TARGET",
                "record_type": "attempt",
                "cross_check_status": "pending",
                "started_at": "2026-07-01T08:00:00+08:00",
            },
            {
                "id": "REV-9999",
                "record_type": "review",
                "target_record_id": "ATT-TARGET",
                "status": "contradicted",
                "reviewed_at": "2026-07-02T08:00:00+08:00",
                "created_at": "2026-07-02T08:01:00+08:00",
            },
            {
                "id": "REV-10000",
                "record_type": "review",
                "target_record_id": "ATT-TARGET",
                "status": "corroborated",
                "reviewed_at": "2026-07-02T08:00:00+08:00",
                "created_at": "2026-07-02T08:01:00+08:00",
            },
        ]
        invalid = learning.invalid_evidence_ids(
            records,
            date(2026, 7, 2),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(invalid, frozenset())

    def test_error_pairs_are_raw_subject_counts_and_respect_reviews(self):
        early = learning.derive_error_pair_counts(
            self.state_records(),
            ATOMS,
            date(2026, 7, 5),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(early[SUBJECT_A]["denominator"], 1)
        self.assertEqual(
            early[SUBJECT_A]["pairs"],
            [
                {
                    "primary": "K",
                    "secondary": None,
                    "count": 1,
                    "record_ids": ["ATT-0002"],
                }
            ],
        )
        self.assertEqual(early[SUBJECT_B]["denominator"], 1)

        later = learning.derive_error_pair_counts(
            self.state_records(),
            ATOMS,
            date(2026, 7, 10),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(later[SUBJECT_A]["denominator"], 2)
        self.assertEqual(
            {
                (item["primary"], item["secondary"])
                for item in later[SUBJECT_A]["pairs"]
            },
            {("K", None), ("M", "P")},
        )

    def test_completed_retest_error_pair_uses_cycle_subject(self):
        records = self.retest_records()
        retest = next(record for record in records if record["id"] == "RET-0201")
        retest["primary_error"] = "C"
        retest["secondary_error"] = "A"

        report = learning.derive_error_pair_counts(
            records,
            ATOMS,
            date(2026, 7, 8),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(report[SUBJECT_A]["denominator"], 1)
        self.assertEqual(
            report[SUBJECT_A]["pairs"][0],
            {
                "primary": "C",
                "secondary": "A",
                "count": 1,
                "record_ids": ["RET-0201"],
            },
        )

    def test_combined_report_is_order_independent_and_requires_date(self):
        records = self.state_records() + self.retest_records()
        first = learning.derive_learning_report(
            records,
            ATOMS,
            date(2026, 7, 8),
            report_timezone=REPORT_TZ,
        )
        second = learning.derive_learning_report(
            list(reversed(records)),
            list(reversed(ATOMS)),
            date(2026, 7, 8),
            report_timezone=REPORT_TZ,
        )
        self.assertEqual(first, second)
        self.assertEqual(first["as_of"], "2026-07-08")

        with self.assertRaises(TypeError):
            learning.derive_learning_report(
                records,
                ATOMS,
                "2026-07-08",
                report_timezone=REPORT_TZ,
            )
        with self.assertRaises(TypeError):
            learning.derive_learning_report(
                records,
                ATOMS,
                datetime(2026, 7, 8, 12, 0),
                report_timezone=REPORT_TZ,
            )

    def test_rendered_status_is_deterministic_raw_and_has_no_outcome_prediction(self):
        records = self.state_records() + self.retest_records()
        first = render_learning_status(
            as_of=date(2026, 7, 8),
            learning_records=records,
            syllabus_atoms=ATOMS,
        )
        second = render_learning_status(
            as_of=date(2026, 7, 8),
            learning_records=list(reversed(records)),
            syllabus_atoms=list(reversed(ATOMS)),
        )

        self.assertEqual(first, second)
        self.assertIn("证据日期：2026-07-08", first)
        self.assertIn("| 科目 | 固定原子数 | N | R | E | S |", first)
        self.assertIn("N/A (0/0)", first)
        self.assertNotRegex(first, r"官方分数|录取预测")


if __name__ == "__main__":
    unittest.main()
