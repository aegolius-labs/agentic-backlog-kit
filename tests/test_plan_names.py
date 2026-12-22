"""A plan and its receipt share one readable name, and receipts survive (R39)."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agentic_backlog_kit.api_benchmark import SimulatedGitHub
from agentic_backlog_kit.cli import main
from agentic_backlog_kit.execution import receipt
from agentic_backlog_kit.manifest import ManifestError
from agentic_backlog_kit.naming import (
    MAX_NAME_LENGTH,
    ReceiptFile,
    name_plan,
    plan_name,
    suggest_name,
    validate_name,
)
from agentic_backlog_kit.sync import sync_plan_from_dict
from tests.helpers import item, manifest

RECEIPTS = Path(".agentic-backlog/receipts")
PLAN = ".agentic-backlog/cache/sync-plan.json"


class _InTemporaryDirectory(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(directory.name)


class NameTests(_InTemporaryDirectory):
    def test_a_name_must_be_a_safe_file_name(self) -> None:
        self.assertEqual("add-login-2", validate_name("add-login-2"))
        for bad in ("", "Add", "a b", "../x", "a/b", "a--b", "-a", "a\n", "nul", "com1", "x" * (MAX_NAME_LENGTH + 1), None, 3):
            with self.subTest(name=bad), self.assertRaises(ManifestError):
                validate_name(bad)

    def test_a_suggested_name_says_what_the_plan_touches(self) -> None:
        def suggest(*ids: str | None) -> str:
            actions = [{"item_id": value} if value else {} for value in ids]
            return suggest_name("sync", {"actions": actions}, today="2026-12-22")

        self.assertEqual("sync-2026-12-22-no-changes", suggest())
        self.assertEqual("sync-2026-12-22-r39", suggest("R39", "R39"))
        self.assertEqual("sync-2026-12-22-r39-and-s-r1-4", suggest("R39", "S-R1-4"))
        self.assertEqual("sync-2026-12-22-a-and-2-more", suggest("A", "B", "C"))
        self.assertEqual("sync-2026-12-22-2-changes", suggest(None, None))
        validate_name(suggest("LONG" * 60) + "-1000")

    def test_names_are_unique_across_plans_and_receipts(self) -> None:
        cache = Path(".agentic-backlog/cache")
        cache.mkdir(parents=True)
        RECEIPTS.mkdir(parents=True)
        (cache / "old-plan.json").write_text('{"name": "in-cache", "digest": "d1"}')
        (RECEIPTS / "by-file.json").write_text("{}")
        (RECEIPTS / "sync-apply.json").write_text('{"plan_name": "in-receipt"}')
        (RECEIPTS / "broken.json").write_text("not json")

        payload = {"digest": "d2", "actions": []}
        for used in ("in-cache", "by-file", "in-receipt"):
            with self.subTest(name=used), self.assertRaises(ManifestError):
                name_plan("sync", payload, name=used, output="elsewhere.json")
        # The same plan, planned again, is still the same plan.
        same = name_plan("sync", {"digest": "d1", "actions": []}, name="in-cache")
        self.assertEqual("in-cache", same["name"])

    def test_a_plan_can_be_revised_in_place_until_it_is_applied(self) -> None:
        output = Path(".agentic-backlog/cache/sync-plan.json")
        output.parent.mkdir(parents=True)
        output.write_text('{"name": "mark-done", "digest": "d1"}')
        revised = {"digest": "d2", "actions": []}

        named = name_plan("sync", revised, name="mark-done", output=str(output.resolve()))
        self.assertEqual("mark-done", named["name"])
        with self.assertRaises(ManifestError):
            name_plan("sync", revised, name="mark-done", output="another-plan.json")
        RECEIPTS.mkdir(parents=True)
        (RECEIPTS / "mark-done.json").write_text("{}")
        with self.assertRaises(ManifestError):
            name_plan("sync", revised, name="mark-done", output=str(output))

    def test_a_repeated_suggestion_gets_a_number(self) -> None:
        payload = {"digest": "d", "actions": []}
        first = name_plan("sync", payload)["name"]
        RECEIPTS.mkdir(parents=True)
        (RECEIPTS / f"{first}.json").write_text("{}")
        self.assertEqual(f"{first}-2", name_plan("sync", payload)["name"])

    def test_a_saved_name_is_checked_before_it_becomes_a_path(self) -> None:
        with self.assertRaises(ManifestError):
            plan_name("sync", {"name": "../../manifest", "digest": "abc"})
        self.assertEqual("sync-0123456789ab", plan_name("sync", {"digest": "0123456789abcdef"}))


class ReceiptFileTests(_InTemporaryDirectory):
    def test_an_existing_receipt_is_never_replaced(self) -> None:
        value = receipt("d", "m", "s", "running", 1, [], "now")
        first = ReceiptFile("add-login")
        self.assertEqual("add-login", first.write(value).plan_name)
        first.write(value)
        again = ReceiptFile("add-login")
        self.assertEqual(RECEIPTS / "add-login-attempt-2.json", again.path)
        with self.assertRaises(ManifestError):
            ReceiptFile("other", str(first.path))

    def test_two_applies_racing_for_one_path_cannot_both_start(self) -> None:
        value = receipt("d", "m", "s", "running", 1, [], "now")
        first, second = ReceiptFile("race"), ReceiptFile("race")
        first.write(value)
        with self.assertRaises(ManifestError):
            second.write(value)
        self.assertFalse(second.started)


class CommandTests(_InTemporaryDirectory):
    def setUp(self) -> None:
        super().setUp()
        self.data = manifest(item("T-1"), item("T-2", depends_on=["T-1"]))
        Path(".agentic-backlog").mkdir()
        Path(".agentic-backlog/manifest.json").write_text(json.dumps(self.data))
        self.github = SimulatedGitHub(self.data)

    def run_command(self, *command: str) -> tuple[int, dict]:
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("agentic_backlog_kit.cli._transport", return_value=self.github),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            status = main(list(command))
        return status, json.loads(err.getvalue() if status else out.getvalue())

    def test_plan_and_receipt_share_the_name_and_the_digest_still_decides(self) -> None:
        status, summary = self.run_command("sync-plan", "--name", "first-sync", "--output", PLAN)
        self.assertEqual((0, "first-sync"), (status, summary["name"]))

        status, refused = self.run_command("sync-apply", "--plan", PLAN, "--confirm", "first-sync")
        self.assertEqual((1, "ApplyAuthorizationError"), (status, refused["error"]))
        self.assertEqual([], self.github.issues)
        self.assertFalse(RECEIPTS.exists())

        # Renaming a reviewed plan leaves its digest, and so its approval, alone.
        saved = json.loads(Path(PLAN).read_text())
        saved["name"] = "renamed"
        self.assertEqual(summary["digest"], sync_plan_from_dict(saved).digest)

        status, applied = self.run_command("sync-apply", "--plan", PLAN, "--confirm", summary["digest"])
        self.assertEqual(0, status)
        self.assertEqual(RECEIPTS / "first-sync.json", Path(applied["receipt"]))
        recorded = json.loads((RECEIPTS / "first-sync.json").read_text())
        self.assertEqual("first-sync", recorded["plan_name"])
        self.assertEqual(summary["digest"], recorded["plan_digest"])
        self.assertEqual("converged", recorded["verification"]["status"])

        status, reused = self.run_command("sync-plan", "--name", "first-sync", "--output", PLAN)
        self.assertEqual((1, "ManifestError"), (status, reused["error"]))

    def test_an_existing_receipt_path_is_refused_before_any_write(self) -> None:
        _, summary = self.run_command("sync-plan", "--output", PLAN)
        Path("mine.json").write_text('{"status": "completed"}')
        status, refused = self.run_command(
            "sync-apply", "--plan", PLAN, "--confirm", summary["digest"], "--receipt", "mine.json"
        )
        self.assertEqual(1, status)
        self.assertIn("never overwritten", refused["message"])
        # The old receipt's status must not be reported as this run's.
        self.assertNotIn("status", refused)
        self.assertEqual([], self.github.issues)
        self.assertEqual('{"status": "completed"}', Path("mine.json").read_text())


if __name__ == "__main__":
    unittest.main()
