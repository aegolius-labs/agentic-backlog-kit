"""What a new user sees when a first command goes wrong.

Every case here ended in a Python traceback, a wrong hint or corrupted text when
the quickstart was walked through as an outside user on 2026-12-24.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agentic_backlog_kit.cli import main
from agentic_backlog_kit.execution import read_failure_hint
from agentic_backlog_kit.github import GitHubApiError, GitHubCliTransport
from agentic_backlog_kit.manifest import load_manifest
from agentic_backlog_kit.mutations import file_sha256, save_manifest

from tests.helpers import item, manifest


TITLE = "Réinitialiser → mot de passe 🎉"


class FirstRunErrorTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.manifest = self.root / "manifest.json"
        self.manifest.write_text(
            json.dumps(manifest(item("A", title=TITLE)), ensure_ascii=False),
            encoding="utf-8",
        )

    def refused(self, *arguments: str) -> dict:
        errors = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(errors):
            status = main(list(arguments))
        self.assertEqual(status, 1)
        return json.loads(errors.getvalue())

    def add(self, content: bytes) -> list[str]:
        path = self.root / "item.json"
        path.write_bytes(content)
        return ["item-add", "--manifest", str(self.manifest), "--input", str(path)]

    def init_plan(self, *extra: str, repository: str = "app") -> list[str]:
        return ["init-plan", "--owner", "acme", "--repository", repository, *extra]

    def test_no_route_to_github_is_an_error_message(self) -> None:
        with patch("agentic_backlog_kit.cli.shutil.which", return_value=None):
            with patch.dict(os.environ):
                os.environ.pop("GH_TOKEN", None)
                os.environ.pop("GITHUB_TOKEN", None)
                automatic = self.refused(*self.init_plan())
                explicit = self.refused(*self.init_plan("--backend", "gh"))
        self.assertIn("GH_TOKEN or GITHUB_TOKEN", automatic["message"])
        self.assertIn("'gh' is not installed", explicit["message"])

    def test_owner_inside_the_repository_name_is_explained(self) -> None:
        failure = self.refused(*self.init_plan(repository="acme/app"))
        self.assertIn("--owner acme --repository app", failure["message"])

    def test_missing_manifest_names_the_next_step(self) -> None:
        failure = self.refused("validate", "--manifest", str(self.root / "none.json"))
        self.assertIn("init-plan", failure["message"])

    def test_unreadable_input_files_are_named(self) -> None:
        missing = ["--manifest", str(self.manifest), "--input", str(self.root / "no.json")]
        self.assertIn("Item file not found", self.refused("item-add", *missing)["message"])
        folder = ["--manifest", str(self.manifest), "--input", str(self.root)]
        self.assertIn("cannot be read", self.refused("item-add", *folder)["message"])
        self.assertIn("line 1, column 2", self.refused(*self.add(b"{bad"))["message"])
        self.assertIn("not UTF-8", self.refused(*self.add(b'{"title": "\xe9"}'))["message"])

    def test_every_missing_field_is_named_at_once(self) -> None:
        message = self.refused(*self.add(b'{"title": "x", "type": "Story"}'))["message"]
        for field in ("description", "acceptance_criteria", "impact", "status"):
            self.assertIn(field, message)

    def test_unknown_type_lists_the_known_ones(self) -> None:
        draft = item("B", item_type="story")
        del draft["id"]
        message = self.refused(*self.add(json.dumps(draft).encode()))["message"]
        self.assertIn("Story", message)

    def test_unknown_item_and_leftover_lock_are_messages(self) -> None:
        shown = self.refused("show", "--manifest", str(self.manifest), "NOPE")
        self.assertIn("NOPE", shown["message"])
        Path(f"{self.manifest}.lock").touch()
        draft = json.dumps(item("B")).encode()
        self.assertIn("delete it", self.refused(*self.add(draft))["message"])

    def test_an_item_saved_while_another_command_runs_is_not_lost(self) -> None:
        def read_then_change(path: str) -> dict:
            data = load_manifest(path)
            changed = {**data, "items": [*data["items"], item("OTHER")]}
            save_manifest(path, changed, expected_sha256=file_sha256(path))
            return data

        arguments = self.add(json.dumps(item("B")).encode())
        with patch("agentic_backlog_kit.cli.load_manifest", side_effect=read_then_change):
            failure = self.refused(*arguments)
        self.assertIn("run the command again", failure["message"])
        saved = load_manifest(self.manifest)["items"]
        self.assertEqual([entry["id"] for entry in saved], ["A", "OTHER"])

    def test_limit_below_one_is_refused(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["prioritize", "--manifest", str(self.manifest), "--limit", "-1"])

    def test_powershell_encodings_are_read(self) -> None:
        for number, encoding in enumerate(("utf-8-sig", "utf-16")):
            with self.subTest(encoding=encoding), redirect_stdout(io.StringIO()):
                draft = json.dumps(item(f"P{number}", title=TITLE), ensure_ascii=False)
                self.assertEqual(main(self.add(draft.encode(encoding))), 0)
        saved = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.assertEqual([entry["title"] for entry in saved["items"]], [TITLE] * 3)

    def test_output_survives_a_legacy_code_page(self) -> None:
        arguments = ("--manifest", str(self.manifest), "--offline")
        for command, extra in (("next", ()), ("gantt", ("--start", "2026-12-24"))):
            with self.subTest(command=command):
                raw = io.BytesIO()
                stream = io.TextIOWrapper(raw, encoding="cp1252")
                with patch.object(sys, "stdout", stream):
                    self.assertEqual(main([command, *arguments, *extra]), 0)
                    stream.flush()
                text = raw.getvalue().decode("utf-8")
                if command == "next":
                    text = json.loads(text)["item"]["title"]
                self.assertIn(TITLE, text)

    def test_gh_answers_are_decoded_as_utf8(self) -> None:
        body = json.dumps({"title": TITLE}, ensure_ascii=False).encode("utf-8")
        script = f"import sys; sys.stdout.buffer.write({body!r})"
        run = subprocess.run

        def answer(command: list[str], **options: object) -> object:
            # A real child process, so the caller's own decoding is what is tested.
            return run([sys.executable, "-c", script], **options)

        with patch("agentic_backlog_kit.github.subprocess.run", side_effect=answer) as call:
            self.assertEqual(GitHubCliTransport().rest("GET", "/x"), {"title": TITLE})
        self.assertEqual(call.call_args.kwargs["encoding"], "utf-8")


class OldPythonTests(unittest.TestCase):
    def test_launcher_names_the_python_it_needs(self) -> None:
        launcher = Path(__file__).resolve().parents[1] / "scripts" / "backlog.py"
        source = compile(launcher.read_text(encoding="utf-8"), str(launcher), "exec")
        with patch.object(sys, "version_info", (3, 9, 6)):
            with self.assertRaisesRegex(SystemExit, "3.11 or later; this is Python 3.9"):
                exec(source, {"__file__": str(launcher), "__name__": "__main__"})


class ReadFailureHintTests(unittest.TestCase):
    def test_a_failed_read_is_never_called_a_write(self) -> None:
        cases = (
            (401, "Bad credentials", "gh auth login"),
            (403, "Resource not accessible by personal access token", "project"),
            (403, "You have exceeded a secondary rate limit", "rate-limited"),
            (200, "GraphQL: Could not resolve to a Repository", "Check the names"),
            (200, "GraphQL: Your token has not been granted the required scopes", "scopes"),
        )
        for status, message, expected in cases:
            with self.subTest(message=message):
                hint = read_failure_hint(GitHubApiError(status, message)) or ""
                self.assertIn(expected, hint)
                self.assertNotIn("this write", hint)

    def test_an_unknown_cause_gets_no_guess(self) -> None:
        self.assertIsNone(read_failure_hint(GitHubApiError(500, "Server error")))


if __name__ == "__main__":
    unittest.main()
