"""Pin that an unstamped copy never passes itself off as release 0.2.0."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agentic_backlog_kit
from agentic_backlog_kit import version
from agentic_backlog_kit.version import TREE_VERSION, describe_source, kit_version


class KitVersionTests(unittest.TestCase):
    def setUp(self) -> None:
        kit_version.cache_clear()
        self.addCleanup(kit_version.cache_clear)

    def test_the_placeholder_is_what_the_tree_declares(self) -> None:
        self.assertEqual(TREE_VERSION, agentic_backlog_kit.__version__)

    def test_a_built_release_reports_its_stamped_version(self) -> None:
        with patch.object(version, "__version__", "1.2.3"):
            self.assertEqual("1.2.3", kit_version())

    def test_an_unstamped_copy_reports_its_source(self) -> None:
        self.assertTrue(kit_version().startswith("source"), kit_version())

    def test_a_plugin_install_reports_the_commit_it_is_named_after(self) -> None:
        self.assertEqual("source+704ab8e72a03", describe_source(Path("/cache/704ab8e72a03")))

    def test_a_copy_inside_another_repository_does_not_report_that_one(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".git").mkdir()
            copy = root / "vendor"
            copy.mkdir()
            self.assertEqual("source", describe_source(copy))

    def test_a_missing_git_still_answers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / ".git").mkdir()
            with patch.object(subprocess, "run", side_effect=FileNotFoundError):
                self.assertEqual("source", describe_source(Path(directory)))


if __name__ == "__main__":
    unittest.main()
