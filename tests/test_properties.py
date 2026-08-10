import string
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypothesis import given, settings, strategies as st


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_PATH = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_PATH))

from harnesslib import core
from harnesslib.validators.learning import learning_record_validation_errors
from harnesslib.validators.sources import source_validation_errors
from harnesslib.validators.study import study_log_validation_errors
from harnesslib.validators.tasks import task_validation_errors


JSON_SCALAR = (
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(max_size=24)
)
JSON_VALUE = st.recursive(
    JSON_SCALAR,
    lambda children: (
        st.lists(children, max_size=4)
        | st.dictionaries(st.text(max_size=16), children, max_size=6)
    ),
    max_leaves=20,
)
HOST_LABEL = st.from_regex(
    r"[a-z0-9](?:[a-z0-9-]{0,10}[a-z0-9])?",
    fullmatch=True,
)
HOSTNAME = st.lists(HOST_LABEL, min_size=1, max_size=4).map(".".join)
PATH_COMPONENT = st.text(
    alphabet=string.ascii_letters + string.digits + "_-",
    min_size=1,
    max_size=16,
)


def assert_error_list(test_case: unittest.TestCase, value) -> None:
    test_case.assertIsInstance(value, list)
    test_case.assertTrue(all(isinstance(item, str) for item in value))


class PropertyTests(unittest.TestCase):
    @settings(
        max_examples=100,
        deadline=None,
        derandomize=True,
        database=None,
    )
    @given(JSON_VALUE)
    def test_source_validator_never_crashes_on_json_shapes(self, value):
        assert_error_list(self, source_validation_errors(value))

    @settings(
        max_examples=100,
        deadline=None,
        derandomize=True,
        database=None,
    )
    @given(JSON_VALUE)
    def test_task_validator_never_crashes_on_json_shapes(self, value):
        assert_error_list(self, task_validation_errors(value, {}))

    @settings(
        max_examples=100,
        deadline=None,
        derandomize=True,
        database=None,
    )
    @given(JSON_VALUE)
    def test_study_validator_never_crashes_on_json_shapes(self, value):
        assert_error_list(self, study_log_validation_errors(value))

    @settings(
        max_examples=100,
        deadline=None,
        derandomize=True,
        database=None,
    )
    @given(JSON_VALUE)
    def test_learning_validator_never_crashes_on_json_shapes(self, value):
        assert_error_list(
            self,
            learning_record_validation_errors(value, [], {}),
        )

    @settings(
        max_examples=100,
        deadline=None,
        derandomize=True,
        database=None,
    )
    @given(HOSTNAME)
    def test_host_normalization_is_canonical_and_rejects_wrappers(
        self,
        hostname,
    ):
        self.assertEqual(
            core.normalized_exact_host(f"{hostname.upper()}."),
            hostname,
        )
        self.assertIsNone(core.normalized_exact_host(f" {hostname}"))
        self.assertIsNone(core.normalized_exact_host(f"{hostname}:443"))

    @settings(
        max_examples=100,
        deadline=None,
        derandomize=True,
        database=None,
    )
    @given(st.lists(PATH_COMPONENT, min_size=1, max_size=4))
    def test_snapshot_path_resolution_cannot_escape_boundary(
        self,
        components,
    ):
        suffix = "/".join(components)
        with tempfile.TemporaryDirectory() as directory:
            project_root = Path(directory) / "project"
            snapshot_root = (project_root / "snapshots").resolve()
            with mock.patch.object(core, "ROOT", project_root):
                inside = core.resolve_data_path(
                    f"snapshots/{suffix}",
                    snapshot_only=True,
                )
                self.assertTrue(
                    inside.is_relative_to(snapshot_root)
                )
                with self.assertRaises(core.HarnessError):
                    core.resolve_data_path(
                        f"snapshots/../outside/{suffix}",
                        snapshot_only=True,
                    )


if __name__ == "__main__":
    unittest.main()
