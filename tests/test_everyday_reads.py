"""What a user reads once the work has moved on GitHub but not in the manifest."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agentic_backlog_kit.cli import main
from agentic_backlog_kit.sync import compose_operational_state

from tests.helpers import item, manifest


def issue(item_id: str, number: int, *, state: str = "open", **fields: str) -> dict:
    return {
        "abk_id": item_id,
        "number": number,
        "title": item_id,
        "body": "",
        "type": "Story",
        "labels": [],
        "state": state,
        "in_project": True,
        "project_fields": fields,
    }


class EverydayReadTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "manifest.json"
        self.data = manifest(
            item("A", status="Ready", sprint="Sprint 1"),
            item("B", status="Ready"),
        )
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        self.snapshot = {
            "issues": [
                issue("A", 1, state="closed", Status="Done", Sprint="Sprint 2"),
                issue("B", 2, state="closed", Status="Ready"),
            ]
        }

    def run_cli(self, *arguments: str) -> dict:
        output = io.StringIO()
        with (
            patch(
                "agentic_backlog_kit.cli._read_snapshot", return_value=self.snapshot
            ) as self.read,
            redirect_stdout(output),
        ):
            status = main([*arguments, "--manifest", str(self.path)])
        self.assertEqual(0, status)
        return json.loads(output.getvalue())

    def test_local_answers_say_so_and_never_read_github(self) -> None:
        for arguments in (("summary",), ("show", "A")):
            with self.subTest(arguments):
                answer = self.run_cli(*arguments)
                self.assertEqual("local-intent", answer["operational_state"])
                self.assertIn("--observed", answer["hint"])
                self.read.assert_not_called()

    def test_observed_answers_follow_the_board(self) -> None:
        summary = self.run_cli("summary", "--observed")
        shown = self.run_cli("show", "A", "--observed")

        self.assertEqual({"Done": 1, "Ready": 1}, summary["by_status"])
        self.assertEqual("github", summary["operational_state"])
        self.assertEqual("Done", shown["item"]["status"])
        self.assertEqual("Sprint 2", shown["item"]["sprint"])
        self.assertEqual(0.0, shown["scores"]["priority_score"])

    def test_next_reports_a_closed_issue_whose_card_is_not_done(self) -> None:
        answer = self.run_cli("next")

        self.assertEqual("B", answer["item"]["id"])
        self.assertEqual(
            [{"item_id": "B", "number": 2, "status": "Ready"}],
            answer["closed_issues_not_done"]["items"],
        )

    def test_the_sync_summary_reports_it_too(self) -> None:
        answer = self.run_cli(
            "sync-plan", "--name", "closed", "--output",
            str(self.path.with_name("closed.json")),
        )

        self.assertEqual(
            ["B"],
            [entry["item_id"] for entry in answer["closed_issues_not_done"]["items"]],
        )

    def test_offline_sprint_planning_never_reaches_for_github(self) -> None:
        errors = io.StringIO()
        with (
            patch("agentic_backlog_kit.cli._transport") as transport,
            redirect_stderr(errors),
        ):
            status = main(
                ["sprint-plan", "--offline", "--sprint", "Sprint 1",
                 "--manifest", str(self.path)]
            )

        self.assertEqual(1, status)
        self.assertIn("--snapshot", errors.getvalue())
        transport.assert_not_called()

    def test_the_report_is_absent_when_issue_and_card_agree(self) -> None:
        self.snapshot["issues"][1]["state"] = "open"

        self.assertNotIn("closed_issues_not_done", self.run_cli("next"))

    def test_a_sprint_cleared_on_the_board_is_cleared_for_planning(self) -> None:
        composed, differences = compose_operational_state(
            self.data, {"issues": [issue("A", 1, Status="Ready")]}
        )

        self.assertIsNone(composed["items"][0]["sprint"])
        self.assertEqual(["sprint"], [entry["field"] for entry in differences])
        self.assertIsNone(differences[0]["remote"])

    def test_an_unfinished_first_projection_keeps_the_manifest_sprint(self) -> None:
        composed, _ = compose_operational_state(self.data, {"issues": [issue("A", 1)]})

        self.assertEqual("Sprint 1", composed["items"][0]["sprint"])

    def test_the_sync_summary_lists_edits_held_back(self) -> None:
        held = [{"item_id": "B", "fields": ["title"]}]
        with patch("agentic_backlog_kit.cli.build_sync_plan") as build:
            from agentic_backlog_kit.sync import build_sync_plan
            from dataclasses import replace

            build.return_value = replace(
                build_sync_plan(self.data, {"issues": []}), held_remote_edits=held
            )
            answer = self.run_cli(
                "sync-plan", "--name", "held", "--output",
                str(self.path.with_name("plan.json")),
            )
        self.assertEqual(held, answer["held_remote_edits"])


if __name__ == "__main__":
    unittest.main()
