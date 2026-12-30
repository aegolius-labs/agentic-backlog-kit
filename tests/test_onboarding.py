"""What init settles for a new user before anything is written."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from agentic_backlog_kit.cli import main
from agentic_backlog_kit.github import GitHubAccessError
from agentic_backlog_kit.onboarding import (
    ignore_generated_files,
    repository_from_remote,
    require_repository_access,
)


class _Transport:
    def __init__(self, headers: dict | None = None, **facts) -> None:
        self.headers = headers or {}
        self.facts = {
            "archived": False,
            "has_issues": True,
            "private": False,
            "permissions": {"push": True},
            **facts,
        }

    def rest_with_headers(self, method, path, payload=None):
        return self.facts, self.headers


class RepositoryAccessTests(unittest.TestCase):
    def problems(self, **kwargs) -> str:
        with self.assertRaises(GitHubAccessError) as raised:
            require_repository_access(_Transport(**kwargs), "acme", "app")
        return str(raised.exception)

    def test_a_ready_repository_passes(self) -> None:
        for headers in (
            {},
            # GitHub sends this for an App token, which has no scopes to report.
            {"X-Oauth-Scopes": ""},
            {"X-OAuth-Scopes": "gist, project, repo"},
            {"x-oauth-scopes": "public_repo, project"},
        ):
            with self.subTest(headers=headers):
                require_repository_access(_Transport(headers), "acme", "app")

    def test_facts_github_leaves_out_are_not_problems(self) -> None:
        transport = _Transport()
        transport.facts = {}

        require_repository_access(transport, "acme", "app")

    def test_every_problem_is_named_at_once(self) -> None:
        message = self.problems(
            headers={"X-Oauth-Scopes": "read:org, read:project"},
            has_issues=False,
            permissions={"push": False},
        )

        self.assertIn("Write role", message)
        self.assertIn("https://github.com/acme/app/settings", message)
        self.assertIn("gh auth refresh -s repo,project", message)

    def test_only_a_fork_is_called_a_fork(self) -> None:
        self.assertNotIn("fork", self.problems(has_issues=False))
        self.assertIn("default for a fork", self.problems(has_issues=False, fork=True))

    def test_a_read_only_project_scope_is_not_enough(self) -> None:
        message = self.problems(headers={"X-Oauth-Scopes": "repo, read:project"})

        self.assertIn("gh auth refresh -s project`", message)

    def test_public_repo_does_not_cover_a_private_repository(self) -> None:
        self.assertIn(
            "-s repo`",
            self.problems(headers={"X-Oauth-Scopes": "public_repo, project"}, private=True),
        )

    def test_an_archived_repository_is_refused(self) -> None:
        self.assertIn("archived", self.problems(archived=True))


class RemoteTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git("init", "-q")

    def git(self, *arguments: str) -> None:
        subprocess.run(["git", "-C", str(self.root), *arguments], check=True)

    def test_reads_every_common_form_of_a_github_remote(self) -> None:
        self.git("remote", "add", "origin", "placeholder")
        for url, expected in (
            ("https://github.com/acme/app.git", ("acme", "app")),
            ("https://github.com/acme/my.app", ("acme", "my.app")),
            ("https://user@github.com/acme/app/", ("acme", "app")),
            ("git@github.com:acme/app.git", ("acme", "app")),
            ("ssh://git@github.com/acme/app.git", ("acme", "app")),
            ("https://gitlab.com/acme/app.git", None),
            ("https://github.com.example.org/acme/app.git", None),
            ("https://example.org/github.com/acme/app", None),
        ):
            with self.subTest(url=url):
                self.git("remote", "set-url", "origin", url)
                self.assertEqual(expected, repository_from_remote(self.root))

    def test_a_clone_without_a_remote_names_nothing(self) -> None:
        self.assertIsNone(repository_from_remote(self.root))

    def test_init_plan_takes_the_repository_from_the_clone(self) -> None:
        self.git("remote", "add", "origin", "git@github.com:acme/app.git")
        snapshot = self.root / "discovery.json"
        snapshot.write_text(
            json.dumps(
                {
                    "owner": {"id": "O", "login": "acme"},
                    "repository": {"id": "R", "name": "app"},
                    "projects": [],
                    "labels": [],
                }
            ),
            encoding="utf-8",
        )
        self.enter()

        output = io.StringIO()
        with redirect_stdout(output):
            status = main(
                ["init-plan", "--snapshot", "discovery.json", "--output", "plan.json"]
            )

        self.assertEqual(0, status)
        self.assertEqual("acme/app", json.loads(output.getvalue())["repository"])

    def test_half_a_repository_name_is_refused(self) -> None:
        self.git("remote", "add", "origin", "git@github.com:acme/app.git")
        self.enter()

        errors = io.StringIO()
        with redirect_stderr(errors):
            self.assertEqual(1, main(["init-plan", "--owner", "other"]))

        self.assertIn("both --owner and --repository", errors.getvalue())

    def enter(self) -> None:
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)


class GeneratedFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.state = self.root / ".agentic-backlog"

    def test_git_sees_only_the_manifest_and_the_rules(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        with redirect_stdout(io.StringIO()):
            main(
                ["init", "--manifest", str(self.state / "manifest.json"), "--owner"]
                + ["acme", "--repository", "app", "--project-number", "1"]
            )
        for name in ("cache/plan.json", "receipts/a.json", "manifest.json.lock"):
            path = self.state / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("{}", encoding="utf-8")

        listed = subprocess.run(
            ["git", "-C", str(self.root), "status", "--porcelain", "-uall"],
            capture_output=True,
            encoding="utf-8",
            check=True,
        ).stdout.split()

        self.assertEqual(
            {".agentic-backlog/.gitignore", ".agentic-backlog/manifest.json"},
            {entry for entry in listed if entry != "??"},
        )

    def test_an_existing_file_and_another_folder_are_left_alone(self) -> None:
        self.state.mkdir()
        rules = self.state / ".gitignore"
        rules.write_text("mine\n", encoding="utf-8")

        self.assertIsNone(ignore_generated_files(self.state / "manifest.json"))
        self.assertIsNone(ignore_generated_files(self.root / "manifest.json"))

        self.assertEqual("mine\n", rules.read_text(encoding="utf-8"))
        self.assertFalse((self.root / ".gitignore").exists())


if __name__ == "__main__":
    unittest.main()
