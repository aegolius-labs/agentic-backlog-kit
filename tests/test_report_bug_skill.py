"""The bug-report skill is a copy of the organization's, unchanged and runnable.

Its source and behavior tests are in aegolius-labs/.github, under
shared/report-aegolius-bug and tests/test_report_bug.py. Change it there, copy
the folder here, then update the digest.
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
SKILL = SKILLS / "report-aegolius-bug"
SOURCE_DIGEST = "b9658d69fe764b22e17bbdf203089c145061ea297cd302d9d6cf1392d92fbf73"  # pragma: allowlist secret


def folder_digest(folder: Path) -> str:
    digest = hashlib.sha256()
    # Path order ignores case on Windows, so sort by the text of the name.
    for path in sorted(folder.rglob("*"), key=lambda path: path.as_posix()):
        if path.is_file() and "__pycache__" not in path.parts:
            name = path.relative_to(folder).as_posix().encode()
            # A Windows checkout may use other line endings.
            text = path.read_bytes().replace(b"\r\n", b"\n")
            digest.update(name + b"\0" + text + b"\0")
    return digest.hexdigest()


class ReportBugSkillTests(unittest.TestCase):
    def test_copy_matches_the_recorded_source(self) -> None:
        self.assertEqual(SOURCE_DIGEST, folder_digest(SKILL))

    def test_nothing_is_allowed_until_a_person_chooses(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            environment = {**os.environ, "AEGOLIUS_HOME": home}
            environment.pop("AEGOLIUS_BUG_REPORTS", None)
            script = SKILL / "scripts" / "report_bug.py"
            result = subprocess.run(
                [sys.executable, "-B", str(script), "status"],
                env=environment,
                capture_output=True,
                encoding="utf-8",
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual("unset", json.loads(result.stdout)["mode"])
            self.assertEqual([], list(Path(home).iterdir()))

    def test_the_other_skills_point_to_it(self) -> None:
        for path in SKILLS.glob("*/SKILL.md"):
            if path.parent != SKILL:
                with self.subTest(skill=path.parent.name):
                    self.assertIn(
                        "$report-aegolius-bug", path.read_text(encoding="utf-8")
                    )


if __name__ == "__main__":
    unittest.main()
