from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from harnesslib import cli
from harnesslib.core import HarnessError


class CliStartupTests(unittest.TestCase):
    def test_configuration_error_during_parser_build_is_reported_cleanly(self):
        stderr = io.StringIO()

        with mock.patch.object(
            cli,
            "build_parser",
            side_effect=HarnessError("config/project.json 无法读取"),
        ), mock.patch("sys.stderr", stderr):
            result = cli.main()

        self.assertEqual(result, 2)
        self.assertEqual(
            stderr.getvalue(),
            "错误：config/project.json 无法读取\n",
        )


if __name__ == "__main__":
    unittest.main()
