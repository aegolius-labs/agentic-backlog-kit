"""The bug-report skill is a copy of the organization's, unchanged and runnable.

Its source and behavior tests are in aegolius-labs/.github, under
shared/report-aegolius-bug and tests/test_report_bug.py. Change it there, copy
the folder here, then update the digest.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
SKILL = SKILLS / "report-aegolius-bug"
SOURCE_DIGEST = "1406928e7c4e2ad292a9eb28b642dd7e68634e5710cc51127de59e22ee9c11c5"  # pragma: allowlist secret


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

    def test_a_report_can_be_piped_from_powershell(self) -> None:
        report = {
            "product": "agentic-backlog-kit",
            "component": "sync-plan",
            "summary": "sync-plan crashes when an item has no parent",
            "did": 'Planned a "small" sync for $5 of caf\u00e9 work.',
            "steps": ["Run sync-plan."],
            "expected": "A plan.",
            "actual": "KeyError: 'parent' and no plan.",
            "impact": "minor",
            "reproduced": True,
            "security": False,
            "private_names": [],
        }
        shells = [
            found for name in ("powershell", "pwsh") if (found := shutil.which(name))
        ]
        if not shells:
            self.assertNotEqual("nt", os.name, "Windows always has PowerShell")
            self.skipTest("no PowerShell")
        script = SKILL / "scripts" / "report_bug.py"
        for shell in shells:
            with self.subTest(shell=shell), tempfile.TemporaryDirectory() as folder:
                command = Path(folder) / "send.ps1"
                command.write_text(
                    f"@'\n{json.dumps(report, indent=2)}\n'@ | "
                    f"& '{sys.executable}' -B '{script}' check - --project '{folder}'\n",
                    encoding="ascii",
                )
                result = subprocess.run(
                    [
                        shell,
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(command),
                    ],
                    env={**os.environ, "AEGOLIUS_HOME": folder},
                    capture_output=True,
                    encoding="utf-8",
                )
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                body = json.loads(result.stdout)["body"]
                self.assertIn('"small" sync for $5 of caf\u00e9 work', body)
                self.assertIn("KeyError: 'parent'", body)

    def test_the_other_skills_point_to_it(self) -> None:
        for path in SKILLS.glob("*/SKILL.md"):
            if path.parent != SKILL:
                with self.subTest(skill=path.parent.name):
                    self.assertIn(
                        "$report-aegolius-bug", path.read_text(encoding="utf-8")
                    )


if __name__ == "__main__":
    unittest.main()
