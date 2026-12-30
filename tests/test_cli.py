from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from agentic_backlog_kit.bootstrap import build_bootstrap_plan
from agentic_backlog_kit.api_benchmark import SimulatedGitHub
from agentic_backlog_kit.cli import main
from agentic_backlog_kit.github import GitHubCliTransport
from agentic_backlog_kit.iterations import build_iteration_plan
from agentic_backlog_kit.scaffold import build_scaffold_plan
from agentic_backlog_kit.snapshot import GitHubSnapshotReader
from agentic_backlog_kit.sync import build_sync_plan

from tests.helpers import is_relationship_query, item, manifest, relationship_data


class CliTests(unittest.TestCase):
    def test_snapshot_command_succeeds_on_the_cli_route(self) -> None:
        issues_path = "repos/aegolius-labs/example/issues?state=all&per_page=100&page=1"
        issue = {
            "id": 101,
            "node_id": "NODE_1",
            "number": 1,
            "html_url": "issue-1",
            "title": "Root",
            "body": "<!-- agentic-backlog-kit:id=T-ROOT;schema=1 -->",
            "state": "open",
            "type": {"name": "Task"},
            "labels": [],
        }
        project = {
            "data": {
                "owner": {
                    "projectV2": {
                        "items": {
                            "nodes": [],
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        }
                    }
                }
            }
        }

        def run(command, **kwargs):
            path = command[4]
            if path == issues_path:
                return subprocess.CompletedProcess(command, 0, json.dumps([issue]), "")
            if path == "graphql" and is_relationship_query(
                json.loads(kwargs["input"])["query"]
            ):
                query = json.loads(kwargs["input"])["query"]
                return subprocess.CompletedProcess(
                    command, 0, json.dumps({"data": relationship_data(query)}), ""
                )
            if path == "graphql":
                return subprocess.CompletedProcess(command, 0, json.dumps(project), "")
            raise AssertionError(f"unexpected gh path: {path}")

        with tempfile.TemporaryDirectory() as directory:
            manifest_path = Path(directory) / "manifest.json"
            manifest_path.write_text(json.dumps(manifest(item("T-ROOT"))), encoding="utf-8")
            output = io.StringIO()
            with (
                patch(
                    "agentic_backlog_kit.cli._transport",
                    return_value=GitHubCliTransport("gh"),
                ),
                patch("agentic_backlog_kit.github.subprocess.run", side_effect=run),
                redirect_stdout(output),
            ):
                self.assertEqual(
                    0,
                    main(
                        [
                            "snapshot",
                            "--manifest",
                            str(manifest_path),
                            "--backend",
                            "gh",
                        ]
                    ),
                )

        snapshot = json.loads(output.getvalue())
        self.assertEqual(1, len(snapshot["issues"]))
        self.assertIsNone(snapshot["issues"][0]["parent_abk_id"])

    def test_init_plan_bounds_discovery_for_gh_and_api_backends(self) -> None:
        discovery = {
            "owner": {"login": "aegolius-labs", "id": "ORG_1"},
            "repository": {"name": "example", "id": "REPO_1"},
            "projects": [
                {
                    "id": "PROJECT_7",
                    "number": 7,
                    "title": "example",
                    "url": "url-7",
                    "closed": False,
                    "linked": True,
                    "fields": [],
                    "views": [],
                }
            ],
            "labels": [],
        }
        for backend in ("gh", "api"):
            with self.subTest(backend=backend):
                transport = Mock()
                transport.rest_with_headers.return_value = ({}, {})
                transport_factory = Mock(return_value=transport)
                reader = Mock()
                reader.return_value.read.return_value = discovery
                with (
                    patch("agentic_backlog_kit.cli._transport", transport_factory),
                    patch(
                        "agentic_backlog_kit.cli.GitHubProjectDiscoveryReader",
                        reader,
                    ),
                    redirect_stdout(io.StringIO()),
                ):
                    self.assertEqual(
                        0,
                        main(
                            [
                                "init-plan",
                                "--owner",
                                "aegolius-labs",
                                "--repository",
                                "example",
                                "--project-number",
                                "7",
                                "--backend",
                                backend,
                            ]
                        ),
                    )

                transport_factory.assert_called_once_with(backend)
                reader.assert_called_once_with(
                    transport,
                    owner="aegolius-labs",
                    repository="example",
                    project_title=None,
                    project_number=7,
                )

    def test_iteration_apply_refreshes_then_verifies_identity_convergence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            plan_path = root / "iteration-plan.json"
            receipt_path = root / "iteration-receipt.json"
            data = manifest()
            data["workflow"]["iteration"] = {
                "field": "Sprint",
                "start_date": "2026-08-03",
                "duration_days": 14,
            }
            old = {
                "id": "ITER_10",
                "title": "Sprint 10",
                "start_date": "2026-08-17",
                "duration_days": 14,
                "completed": False,
            }
            field = {
                "id": "FIELD_SPRINT",
                "name": "Sprint",
                "data_type": "ITERATION",
                "iteration_configuration": {
                    "start_date": "2026-08-03",
                    "duration_days": 14,
                    "iterations": [old],
                    "completed_iterations": [],
                },
            }
            before = {"fields": [field], "views": [], "labels": []}
            after = {
                "fields": [
                    {
                        **field,
                        "iteration_configuration": {
                            **field["iteration_configuration"],
                            "iterations": [
                                old,
                                {
                                    "id": "ITER_11",
                                    "title": "Sprint 11",
                                    "start_date": "2026-08-31",
                                    "duration_days": 14,
                                    "completed": False,
                                },
                            ],
                        },
                    }
                ],
                "views": [],
                "labels": [],
            }
            plan = build_iteration_plan(
                data, before, target="@next", as_of="2026-08-27"
            )
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            plan_path.write_text(json.dumps(plan.as_dict()), encoding="utf-8")
            reader = Mock()
            reader.return_value.read.side_effect = [before, after]

            with (
                patch("agentic_backlog_kit.cli._transport", return_value=object()),
                patch("agentic_backlog_kit.cli.GitHubScaffoldSnapshotReader", reader),
                patch("agentic_backlog_kit.cli.GitHubService"),
                patch(
                    "agentic_backlog_kit.cli.GitHubScaffoldExecutor",
                    return_value=lambda action: None,
                ),
                redirect_stdout(io.StringIO()) as output,
            ):
                result = main(
                    [
                        "iteration-apply",
                        "--manifest",
                        str(manifest_path),
                        "--plan",
                        str(plan_path),
                        "--confirm",
                        plan.digest,
                        "--receipt",
                        str(receipt_path),
                    ]
                )

            self.assertEqual(0, result)
            self.assertEqual(2, reader.return_value.read.call_count)
            self.assertTrue(json.loads(output.getvalue())["verified"])
            self.assertEqual("completed", json.loads(receipt_path.read_text())["status"])

    def test_iteration_apply_initializes_empty_field_and_verifies_server_identity(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            plan_path = root / "iteration-plan.json"
            receipt_path = root / "iteration-receipt.json"
            data = manifest()
            data["workflow"]["iteration"] = {
                "field": "Sprint",
                "start_date": "2026-09-07",
                "duration_days": 14,
            }
            empty_field = {
                "id": "FIELD_SPRINT",
                "name": "Sprint",
                "data_type": "ITERATION",
                "iteration_configuration": {
                    "start_date": None,
                    "duration_days": 14,
                    "iterations": [],
                    "completed_iterations": [],
                },
            }
            before = {"fields": [empty_field], "views": [], "labels": []}
            after = {
                "fields": [
                    {
                        **empty_field,
                        "iteration_configuration": {
                            "start_date": "2026-09-07",
                            "duration_days": 14,
                            "iterations": [
                                {
                                    "id": "ITER_SERVER_1",
                                    "title": "Sprint 1",
                                    "start_date": "2026-09-07",
                                    "duration_days": 14,
                                    "completed": False,
                                }
                            ],
                            "completed_iterations": [],
                        },
                    }
                ],
                "views": [],
                "labels": [],
            }
            plan = build_iteration_plan(
                data, before, target="Sprint 1", as_of="2026-09-07"
            )
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            plan_path.write_text(json.dumps(plan.as_dict()), encoding="utf-8")
            reader = Mock()
            reader.return_value.read.side_effect = [before, after]
            executed = []

            with (
                patch("agentic_backlog_kit.cli._transport", return_value=object()),
                patch("agentic_backlog_kit.cli.GitHubScaffoldSnapshotReader", reader),
                patch("agentic_backlog_kit.cli.GitHubService"),
                patch(
                    "agentic_backlog_kit.cli.GitHubScaffoldExecutor",
                    return_value=executed.append,
                ),
                redirect_stdout(io.StringIO()) as output,
            ):
                result = main(
                    [
                        "iteration-apply",
                        "--manifest",
                        str(manifest_path),
                        "--plan",
                        str(plan_path),
                        "--confirm",
                        plan.digest,
                        "--receipt",
                        str(receipt_path),
                    ]
                )

            self.assertEqual(0, result)
            self.assertEqual(2, reader.return_value.read.call_count)
            self.assertEqual(1, len(executed))
            payload = json.loads(output.getvalue())
            self.assertTrue(payload["verified"])
            self.assertEqual("ITER_SERVER_1", payload["resolved_iteration_id"])
            self.assertEqual("completed", json.loads(receipt_path.read_text())["status"])

    def test_iteration_commands_say_what_happened_and_what_is_next(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = manifest()
            data["workflow"]["iteration"] = {
                "field": "Sprint",
                "start_date": "2026-09-07",
                "duration_days": 14,
            }
            before = {
                "fields": [
                    {
                        "id": "FIELD_SPRINT",
                        "name": "Sprint",
                        "data_type": "ITERATION",
                        "iteration_configuration": {
                            "start_date": None,
                            "duration_days": 0,
                            "iterations": [],
                            "completed_iterations": [],
                        },
                    }
                ],
                "views": [],
                "labels": [],
            }
            (root / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
            (root / "snapshot.json").write_text(json.dumps(before), encoding="utf-8")
            files = ["--manifest", str(root / "manifest.json")]
            with redirect_stdout(io.StringIO()) as planned:
                main(
                    ["iteration-plan", *files, "--target", "Sprint 1"]
                    + ["--as-of", "2026-09-07", "--output", str(root / "plan.json")]
                    + ["--snapshot", str(root / "snapshot.json")]
                )
            summary = json.loads(planned.getvalue())
            self.assertFalse(summary["ready"])
            self.assertIn("apply this plan to create 'Sprint 1'", summary["next_step"])

            # GitHub accepts the write, and the refresh does not show the sprint.
            reader = Mock()
            reader.return_value.read.side_effect = [before, before]
            with (
                patch("agentic_backlog_kit.cli._transport", return_value=object()),
                patch("agentic_backlog_kit.cli.GitHubScaffoldSnapshotReader", reader),
                patch("agentic_backlog_kit.cli.GitHubService"),
                patch("agentic_backlog_kit.cli.GitHubScaffoldExecutor"),
                redirect_stderr(io.StringIO()) as refused,
            ):
                status = main(
                    ["iteration-apply", *files, "--plan", str(root / "plan.json")]
                    + ["--confirm", summary["digest"]]
                    + ["--receipt", str(root / "receipt.json")]
                )
            self.assertEqual(1, status)
            self.assertIn(
                "schedule was already written", json.loads(refused.getvalue())["message"]
            )

    def test_init_apply_captures_created_number_and_emits_fresh_scaffold_plan(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan_path = root / "bootstrap-plan.json"
            manifest_path = root / "manifest.json"
            scaffold_path = root / "scaffold-plan.json"
            receipt_path = root / "init-receipt.json"
            plan = build_bootstrap_plan(
                "aegolius-labs",
                "example",
                {
                    "owner": {
                        "login": "aegolius-labs",
                        "id": "ORG_1",
                        "type": "Organization",
                    },
                    "repository": {"name": "example", "id": "REPO_1"},
                    "projects": [],
                    "labels": [],
                },
            )
            plan_path.write_text(json.dumps(plan.as_dict()), encoding="utf-8")
            transport = InitApplyTransport()

            with patch("agentic_backlog_kit.cli._transport", return_value=transport):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(
                        0,
                        main(
                            [
                                "init-apply",
                                "--manifest",
                                str(manifest_path),
                                "--plan",
                                str(plan_path),
                                "--confirm",
                                plan.digest,
                                "--scaffold-plan",
                                str(scaffold_path),
                                "--receipt",
                                str(receipt_path),
                            ]
                        ),
                    )

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            scaffold = json.loads(scaffold_path.read_text(encoding="utf-8"))
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertEqual(11, manifest["github"]["project_number"])
            self.assertGreater(scaffold["action_count"], 0)
            self.assertEqual("completed", receipt["status"])

    def test_init_plan_can_start_with_owner_and_repository_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            snapshot_path = Path(directory) / "discovery.json"
            plan_path = Path(directory) / "bootstrap-plan.json"
            snapshot_path.write_text(
                json.dumps(
                    {
                        "owner": {"login": "aegolius-labs", "id": "ORG_1"},
                        "repository": {"name": "example", "id": "REPO_1"},
                        "projects": [],
                        "labels": [],
                    }
                ),
                encoding="utf-8",
            )

            with redirect_stdout(io.StringIO()):
                self.assertEqual(
                    0,
                    main(
                        [
                            "init-plan",
                            "--owner",
                            "aegolius-labs",
                            "--repository",
                            "example",
                            "--snapshot",
                            str(snapshot_path),
                            "--output",
                            str(plan_path),
                        ]
                    ),
                )

            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            self.assertEqual("project.create", plan["actions"][0]["kind"])
            self.assertEqual("example", plan["actions"][0]["payload"]["title"])

    def test_init_validate_and_prioritize_are_local_and_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manifest_path = Path(directory) / "manifest.json"
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(
                    0,
                    main(
                        [
                            "init",
                            "--manifest",
                            str(manifest_path),
                            "--owner",
                            "aegolius-labs",
                            "--repository",
                            "example",
                            "--project-number",
                            "1",
                        ]
                    ),
                )
            self.assertTrue(manifest_path.exists())

            with redirect_stdout(io.StringIO()):
                self.assertEqual(
                    0, main(["validate", "--manifest", str(manifest_path)])
                )

            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["items"] = [
                {
                    "id": "T-1",
                    "title": "First task",
                    "type": "Task",
                    "description": "Do the first useful thing",
                    "acceptance_criteria": ["A test proves it works"],
                    "parent": None,
                    "depends_on": [],
                    "impact": 3,
                    "effort": 2,
                    "business_value": 4,
                    "enabler_value": 0,
                    "status": "Ready",
                    "maturity": "ready",
                    "sprint": None,
                }
            ]
            manifest_path.write_text(json.dumps(data), encoding="utf-8")

            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(
                    0,
                    main(
                        [
                            "prioritize",
                            "--manifest",
                            str(manifest_path),
                            "--limit",
                            "1",
                            "--offline",
                        ]
                    ),
                )
            result = json.loads(output.getvalue())
            self.assertEqual("T-1", result["items"][0]["id"])

    def test_init_refuses_to_overwrite_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manifest_path = Path(directory) / "manifest.json"
            manifest_path.write_text("keep", encoding="utf-8")

            refused = io.StringIO()
            with redirect_stderr(refused):
                status = main(
                    [
                        "init",
                        "--manifest",
                        str(manifest_path),
                        "--owner",
                        "aegolius-labs",
                        "--repository",
                        "example",
                        "--project-number",
                        "1",
                    ]
                )

            # A refusal reads as JSON on stderr, not a traceback.
            self.assertEqual(1, status)
            failure = json.loads(refused.getvalue())
            self.assertEqual("FileExistsError", failure["error"])
            self.assertIn("already exists", failure["message"])
            self.assertIn("--force", failure["hint"])
            self.assertEqual("keep", manifest_path.read_text(encoding="utf-8"))

    def test_sync_apply_refreshes_remote_state_and_writes_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            plan_path = root / "plan.json"
            receipt_path = root / "receipt.json"
            data = manifest(item("T-1"), item("T-2", depends_on=["T-1"]))
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            github = SimulatedGitHub(data)
            remote = GitHubSnapshotReader(
                github, owner="aegolius-labs", repository="example", project_number=1
            ).read()
            plan = build_sync_plan(data, remote)
            plan_path.write_text(json.dumps(plan.as_dict()), encoding="utf-8")

            with (
                patch("agentic_backlog_kit.cli._transport", return_value=github),
                redirect_stdout(io.StringIO()),
            ):
                result = main(
                    [
                        "sync-apply",
                        "--manifest",
                        str(manifest_path),
                        "--plan",
                        str(plan_path),
                        "--confirm",
                        plan.digest,
                        "--receipt",
                        str(receipt_path),
                    ]
                )

            self.assertEqual(0, result)
            self.assertEqual(2, len(github.issues))
            saved = json.loads(receipt_path.read_text())
            self.assertEqual("completed", saved["status"])
            self.assertEqual("converged", saved["verification"]["status"])
            self.assertFalse(saved["verification"]["lag_observed"])
            self.assertEqual(1, saved["verification"]["reads"])

    def test_sync_apply_takes_a_priority_only_plan_without_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            plan_path = root / "plan.json"
            receipt_path = root / "receipt.json"
            data = manifest(item("T-1"), item("T-2", depends_on=["T-1"]))
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            github = SimulatedGitHub(data)
            reader = GitHubSnapshotReader(
                github, owner="aegolius-labs", repository="example", project_number=1
            )
            first = build_sync_plan(data, reader.read())
            plan_path.write_text(json.dumps(first.as_dict()), encoding="utf-8")
            command = [
                "sync-apply",
                "--manifest",
                str(manifest_path),
                "--plan",
                str(plan_path),
                "--receipt",
                str(receipt_path),
            ]

            with (
                patch("agentic_backlog_kit.cli._transport", return_value=github),
                redirect_stdout(io.StringIO()),
            ):
                refused = io.StringIO()
                with redirect_stderr(refused):
                    self.assertEqual(1, main(command))
                self.assertEqual(
                    "ApplyAuthorizationError", json.loads(refused.getvalue())["error"]
                )
                self.assertIn("Priority", json.loads(refused.getvalue())["message"])
                self.assertEqual([], github.issues)
                printed = io.StringIO()
                with redirect_stdout(printed):
                    self.assertEqual(0, main(command + ["--confirm", first.digest]))
                # The receipt file keeps each action; the command prints counts.
                summary = json.loads(printed.getvalue())
                saved = json.loads(receipt_path.read_text(encoding="utf-8"))
                self.assertNotIn("completed_actions", summary)
                self.assertEqual(2, summary["completed_by_kind"]["issue.create"])
                self.assertEqual(
                    len(saved["completed_actions"]),
                    sum(summary["completed_by_kind"].values()),
                )

                # Only the kit-derived score is stale now.
                for project_item in github.project_items:
                    project_item["fields"]["Priority"] = 0.0
                stale = build_sync_plan(data, reader.read())
                self.assertTrue(stale.priority_only)
                plan_path.write_text(json.dumps(stale.as_dict()), encoding="utf-8")

                receipt_path = root / "priority-receipt.json"
                command[-1] = str(receipt_path)
                self.assertEqual(0, main(command))

            saved = json.loads(receipt_path.read_text())
            self.assertEqual("completed", saved["status"])
            self.assertEqual("priority-only", saved["authorization"])
            self.assertEqual("converged", saved["verification"]["status"])

    def test_scaffold_apply_refreshes_remote_state_and_writes_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            plan_path = root / "plan.json"
            receipt_path = root / "receipt.json"
            data = manifest()
            data["workflow"]["iteration"] = {
                "field": "Sprint",
                "start_date": "2026-09-07",
                "duration_days": 14,
            }
            snapshot = {"fields": [], "views": [], "labels": []}
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            plan = build_scaffold_plan(data, snapshot)
            plan_path.write_text(json.dumps(plan.as_dict()), encoding="utf-8")
            reader = Mock()
            reader.return_value.read.return_value = snapshot

            with (
                patch("agentic_backlog_kit.cli._transport", return_value=object()),
                patch("agentic_backlog_kit.cli.GitHubScaffoldSnapshotReader", reader),
                patch("agentic_backlog_kit.cli.GitHubService"),
                patch(
                    "agentic_backlog_kit.cli.GitHubScaffoldExecutor",
                    return_value=lambda action: None,
                ),
                redirect_stdout(io.StringIO()),
            ):
                result = main(
                    [
                        "scaffold-apply",
                        "--manifest",
                        str(manifest_path),
                        "--plan",
                        str(plan_path),
                        "--confirm",
                        plan.digest,
                        "--receipt",
                        str(receipt_path),
                    ]
                )

            self.assertEqual(0, result)
            reader.return_value.read.assert_called_once_with()
            self.assertEqual(
                "completed", json.loads(receipt_path.read_text())["status"]
            )


    def test_stale_scaffold_apply_reports_json_error_not_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            plan_path = root / "plan.json"
            data = manifest()
            data["workflow"]["iteration"] = {"field": "Sprint", "start_date": "2026-09-07", "duration_days": 14}
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            plan = build_scaffold_plan(data, {"fields": [], "views": [], "labels": []})
            plan_path.write_text(json.dumps(plan.as_dict()), encoding="utf-8")
            reader = Mock()
            reader.return_value.read.return_value = {
                "fields": [],
                "views": [],
                "labels": [{"name": "type:task"}],
            }
            stderr = io.StringIO()

            with (
                patch("agentic_backlog_kit.cli._transport", return_value=object()),
                patch("agentic_backlog_kit.cli.GitHubScaffoldSnapshotReader", reader),
                patch("agentic_backlog_kit.cli.GitHubService"),
                patch("agentic_backlog_kit.cli.GitHubScaffoldExecutor"),
                redirect_stdout(io.StringIO()),
                redirect_stderr(stderr),
            ):
                result = main(
                    [
                        "scaffold-apply",
                        "--manifest",
                        str(manifest_path),
                        "--plan",
                        str(plan_path),
                        "--confirm",
                        plan.digest,
                    ]
                )

            self.assertEqual(1, result)
            failure = json.loads(stderr.getvalue())
            self.assertEqual("ScaffoldAuthorizationError", failure["error"])
            self.assertIn("rebuild and reconfirm", failure["message"])


class InitApplyTransport:
    def __init__(self) -> None:
        self.graphql_count = 0

    def graphql(self, query: str, variables: dict):
        self.graphql_count += 1
        if "DiscoverProjects" in query:
            return {
                "owner": {
                    "__typename": "Organization",
                    "id": "ORG_1",
                    "projectsV2": {
                        "nodes": [],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
                "repository": {
                    "id": "REPO_1",
                    "name": "example",
                    "projectsV2": {
                        "nodes": [],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
            }
        if "CreateProject" in query:
            return {
                "createProjectV2": {
                    "projectV2": {
                        "id": "PROJECT_11",
                        "number": 11,
                        "title": "example",
                        "url": "project-url",
                    }
                }
            }
        return {
            "owner": {
                "projectV2": {
                    "fields": {"nodes": []},
                    "views": {"nodes": []},
                }
            }
        }

    def rest(self, method: str, path: str, payload=None):
        return []


if __name__ == "__main__":
    unittest.main()
