from __future__ import annotations

import unittest
from subprocess import CompletedProcess
from unittest.mock import patch

from agentic_backlog_kit.github import (
    GitHubApiError,
    GitHubCliTransport,
    GitHubIssueRef,
    GitHubPlanExecutor,
    GitHubScaffoldExecutor,
    GitHubService,
    RateLimitBudget,
)
from agentic_backlog_kit.scaffold import ScaffoldAction
from agentic_backlog_kit.sync import apply_plan, build_sync_plan

from tests.helpers import item, manifest


class FakeService:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.next_number = 10

    def create_issue(self, item_id: str, payload: dict) -> GitHubIssueRef:
        self.calls.append(("create_issue", item_id))
        number = self.next_number
        self.next_number += 1
        return GitHubIssueRef(
            item_id=item_id,
            number=number,
            database_id=1000 + number,
            node_id=f"ISSUE_{number}",
            url=f"https://github.com/aegolius-labs/example/issues/{number}",
        )

    def update_issue(self, issue: GitHubIssueRef, payload: dict) -> None:
        self.calls.append(("update_issue", issue.item_id, payload))

    def add_project_item(self, issue: GitHubIssueRef, fields: dict) -> None:
        self.calls.append(("add_project_item", issue.item_id, fields))

    def set_project_fields(self, issue: GitHubIssueRef, fields: dict) -> None:
        self.calls.append(("set_project_fields", issue.item_id, fields))

    def set_parent(self, child: GitHubIssueRef, parent: GitHubIssueRef) -> None:
        self.calls.append(("set_parent", child.item_id, parent.item_id))

    def add_dependency(self, issue: GitHubIssueRef, blocker: GitHubIssueRef) -> None:
        self.calls.append(("add_dependency", issue.item_id, blocker.item_id))


class FakeTransport:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.graphql_queries: list[str] = []
        self.responses: list[object] = []

    def rest(self, method: str, path: str, payload: dict | None = None):
        self.calls.append((method, path, payload))
        response = self.responses.pop(0) if self.responses else {}
        if isinstance(response, Exception):
            raise response
        return response

    def graphql(self, query: str, variables: dict):
        self.graphql_queries.append(query)
        self.calls.append(("GRAPHQL", variables))
        response = self.responses.pop(0) if self.responses else {}
        if isinstance(response, Exception):
            raise response
        return response


class GitHubCliTransportTests(unittest.TestCase):
    def test_parent_absence_exposes_http_404_from_exact_cli_message(self) -> None:
        for message in (
            "gh: No parent issue found (HTTP 404)",
            "No parent issue found (HTTP 404)",
        ):
            with self.subTest(message=message):
                result = CompletedProcess(["gh"], 1, stdout="", stderr=message + "\n")
                transport = GitHubCliTransport("gh")

                with patch(
                    "agentic_backlog_kit.github.subprocess.run", return_value=result
                ):
                    with self.assertRaises(GitHubApiError) as raised:
                        transport.rest(
                            "GET", "/repos/aegolius-labs/example/issues/1/parent"
                        )

                self.assertEqual(404, raised.exception.status)
                self.assertEqual(message, raised.exception.message)

    def test_a_404_that_is_not_the_exact_parent_absence_stays_fatal(self) -> None:
        """The reader treats a 404 on that endpoint as "no parent".

        ``GET .../parent`` also answers 404 when the issue itself is absent, so
        mapping any 404 there would turn a missing issue into a silent success.
        Only the exact endpoint and message pair is mapped; every other 404
        keeps its exit code and stays fatal.
        """

        cases = [
            ("POST", "/repos/aegolius-labs/example/issues/1/parent", "No parent issue found (HTTP 404)"),
            ("GET", "/repos/aegolius-labs/example/issues/1", "No parent issue found (HTTP 404)"),
            ("GET", "/repos/aegolius-labs/example/issues/1/parent", "No parent issue found (HTTP 404): extra detail"),
            ("GET", "/repos/aegolius-labs/example/issues/1/parent", "gh: No parent issue found (HTTP 404): extra detail"),
            ("GET", "/repos/aegolius-labs/example/issues/1", "gh: No parent issue found (HTTP 404)"),
            ("POST", "/repos/aegolius-labs/example/issues/1/parent", "gh: No parent issue found (HTTP 404)"),
            ("GET", "/repos/aegolius-labs/example/issues/1/parent?verbose=true", "No parent issue found (HTTP 404)"),
            ("GET", "/repos/aegolius-labs/example/issues/1/parent/", "No parent issue found (HTTP 404)"),
            ("GET", "/repos/aegolius-labs/example/issues/1/parent", "gh: Not Found (HTTP 404)"),
        ]

        for method, path, message in cases:
            with self.subTest(method=method, path=path, message=message):
                result = CompletedProcess(["gh"], 1, stdout="", stderr=message)
                transport = GitHubCliTransport("gh")
                with patch(
                    "agentic_backlog_kit.github.subprocess.run", return_value=result
                ):
                    with self.assertRaises(GitHubApiError) as raised:
                        transport.rest(method, path)
                self.assertNotEqual(404, raised.exception.status)

    def test_a_failure_with_no_reported_status_keeps_its_exit_code(self) -> None:
        for message in ("gh: authentication required", "authentication required"):
            with self.subTest(message=message):
                result = CompletedProcess(["gh"], 1, stdout="", stderr=message)
                transport = GitHubCliTransport("gh")
                with patch(
                    "agentic_backlog_kit.github.subprocess.run", return_value=result
                ):
                    with self.assertRaises(GitHubApiError) as raised:
                        transport.rest("GET", "/repos/aegolius-labs/example/issues/1")
                self.assertEqual(1, raised.exception.status)

    def test_issue_write_exposes_http_422_from_cli_diagnostic(self) -> None:
        """A CLI 422 must select the same label fallback the direct API selects."""

        for method, path in (
            ("POST", "/repos/aegolius-labs/example/issues"),
            ("PATCH", "/repos/aegolius-labs/example/issues/35"),
        ):
            with self.subTest(method=method, path=path):
                result = CompletedProcess(
                    ["gh"], 1, stdout="", stderr="gh: Validation Failed (HTTP 422)"
                )
                transport = GitHubCliTransport("gh")

                with patch(
                    "agentic_backlog_kit.github.subprocess.run", return_value=result
                ):
                    with self.assertRaises(GitHubApiError) as raised:
                        transport.rest(method, path, {"title": "x"})

                self.assertEqual(422, raised.exception.status)

    def test_the_reported_status_is_recovered_for_every_non_404_failure(self) -> None:
        """Callers branch on status to explain a failure and to choose a fallback.

        Reporting the exit code instead left the CLI route without the hints
        and the recovery the direct API route had for the identical request,
        which is the peer-route claim failing quietly.
        """

        cases = [
            ("POST", "/repos/aegolius-labs/example/issues", "gh: Validation Failed (HTTP 422)", 422),
            ("PATCH", "/repos/aegolius-labs/example/issues/35", "gh: Validation Failed (HTTP 422)", 422),
            ("POST", "/repos/aegolius-labs/example/issues/1/sub_issues", "gh: Validation Failed (HTTP 422)", 422),
            ("POST", "graphql", "gh: Validation Failed (HTTP 422)", 422),
            ("POST", "/repos/aegolius-labs/example/issues", "gh: API rate limit exceeded (HTTP 429)", 429),
            ("GET", "/repos/aegolius-labs/example/issues/1/parent", "gh: Resource not accessible by integration (HTTP 403)", 403),
            ("POST", "/repos/aegolius-labs/example/issues", "gh: Server Error (HTTP 500)", 500),
        ]

        for method, path, message, expected in cases:
            with self.subTest(method=method, path=path, message=message):
                result = CompletedProcess(["gh"], 1, stdout="", stderr=message)
                # Retrying the 429 is S-R28-2's concern; this asserts the status.
                transport = GitHubCliTransport(
                    "gh", rate_limit=RateLimitBudget(max_attempts=1)
                )
                with patch(
                    "agentic_backlog_kit.github.subprocess.run", return_value=result
                ):
                    with self.assertRaises(GitHubApiError) as raised:
                        transport.rest(method, path, {"title": "x"})
                self.assertEqual(expected, raised.exception.status)

    def test_a_422_outside_issue_creation_is_not_turned_into_a_label(self) -> None:
        """Recovering the status must not widen where the fallback applies.

        The label fallback belongs to creating or updating an issue. A 422 from
        linking a sub-issue is a different failure and must stay fatal.
        """

        service = GitHubService(
            GitHubCliTransport("gh"),
            owner="o",
            repository="r",
            project_number=1,
            issue_type_mode="native_or_label",
        )
        child = GitHubIssueRef("T-1", 1, 10, "I_1", "u")
        parent = GitHubIssueRef("T-0", 2, 20, "I_2", "u")
        result = CompletedProcess(
            ["gh"], 1, stdout="", stderr="gh: Validation Failed (HTTP 422)"
        )

        with patch("agentic_backlog_kit.github.subprocess.run", return_value=result):
            with self.assertRaises(GitHubApiError) as raised:
                service.set_parent(child, parent)

        self.assertEqual(422, raised.exception.status)


class GitHubExecutorTests(unittest.TestCase):
    def test_created_issue_ids_are_available_to_later_relationship_actions(self) -> None:
        data = manifest(item("T-BASE"), item("T-VALUE", depends_on=["T-BASE"]))
        plan = build_sync_plan(data, {"issues": []})
        service = FakeService()
        executor = GitHubPlanExecutor(service, remote_snapshot={"issues": []})

        apply_plan(
            plan,
            executor=executor,
            confirmation=plan.digest,
            manifest=data,
            remote_snapshot={"issues": []},
        )

        self.assertEqual(
            [
                "create_issue",
                "create_issue",
                "add_project_item",
                "add_project_item",
                "add_dependency",
            ],
            [call[0] for call in service.calls],
        )
        self.assertEqual(("add_dependency", "T-VALUE", "T-BASE"), service.calls[-1])

    def test_snapshot_seeds_existing_issue_identity(self) -> None:
        service = FakeService()
        snapshot = {
            "issues": [
                {
                    "abk_id": "T-1",
                    "number": 7,
                    "id": 700,
                    "node_id": "ISSUE_7",
                    "url": "https://github.com/aegolius-labs/example/issues/7",
                }
            ]
        }
        executor = GitHubPlanExecutor(service, remote_snapshot=snapshot)

        from agentic_backlog_kit.sync import SyncAction

        executor(SyncAction("issue.update", "T-1", {"title": "New title"}))

        self.assertEqual("T-1", service.calls[0][1])


class GitHubServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.transport = FakeTransport()
        self.service = GitHubService(
            self.transport,
            owner="aegolius-labs",
            repository="example",
            project_number=1,
            issue_type_mode="native_or_label",
        )
        self.child = GitHubIssueRef("T-1", 11, 111, "NODE_11", "child-url")
        self.parent = GitHubIssueRef("F-1", 7, 77, "NODE_7", "parent-url")

    def test_uses_current_rest_endpoints_for_hierarchy_and_dependencies(self) -> None:
        self.service.set_parent(self.child, self.parent)
        self.service.add_dependency(self.child, self.parent)

        self.assertEqual(
            (
                "POST",
                "/repos/aegolius-labs/example/issues/7/sub_issues",
                {"sub_issue_id": 111, "replace_parent": True},
            ),
            self.transport.calls[0],
        )
        self.assertEqual(
            (
                "POST",
                "/repos/aegolius-labs/example/issues/11/dependencies/blocked_by",
                {"issue_id": 77},
            ),
            self.transport.calls[1],
        )

    def test_native_or_label_retries_issue_creation_with_a_type_label(self) -> None:
        self.transport.responses = [
            GitHubApiError(422, "Unknown issue type"),
            {
                "number": 12,
                "id": 1200,
                "node_id": "NODE_12",
                "html_url": "issue-url",
            },
        ]

        issue = self.service.create_issue(
            "T-1",
            {
                "title": "Task",
                "body": "Body",
                "type": "Task",
                "fallback_label": "type:task",
            },
        )

        self.assertEqual(12, issue.number)
        self.assertEqual(["type:task"], self.transport.calls[1][2]["labels"])
        self.assertNotIn("type", self.transport.calls[1][2])

    def test_type_update_fallback_preserves_unmanaged_labels(self) -> None:
        self.transport.responses = [GitHubApiError(422, "Unknown issue type"), {}]

        self.service.update_issue(
            self.child,
            {
                "type": "Task",
                "fallback_label": "type:task",
                "labels": ["customer", "type:task"],
            },
        )

        self.assertEqual(
            {"labels": ["customer", "type:task"]}, self.transport.calls[1][2]
        )

    def test_creation_labels_an_issue_whose_type_github_silently_dropped(self) -> None:
        # A personal-account repository accepts a typed issue with 201 and
        # leaves its type null instead of answering 422.
        self.transport.responses = [
            {
                "number": 12,
                "id": 1200,
                "node_id": "NODE_12",
                "html_url": "issue-url",
                "type": None,
            },
            [],
        ]

        issue = self.service.create_issue(
            "T-1",
            {
                "title": "Task",
                "body": "Body",
                "type": "Task",
                "fallback_label": "type:task",
            },
        )

        self.assertEqual(12, issue.number)
        self.assertEqual(
            ("POST", "/repos/aegolius-labs/example/issues/12/labels", {"labels": ["type:task"]}),
            self.transport.calls[1],
        )

    def test_creation_labels_an_issue_from_a_repository_without_issue_types(self) -> None:
        # A personal-account repository omits the `type` field entirely.
        self.transport.responses = [
            {"number": 12, "id": 1200, "node_id": "NODE_12", "html_url": "issue-url"},
            [],
        ]

        self.service.create_issue(
            "T-1",
            {"title": "Task", "body": "", "type": "Task", "fallback_label": "type:task"},
        )

        self.assertEqual(
            ("POST", "/repos/aegolius-labs/example/issues/12/labels", {"labels": ["type:task"]}),
            self.transport.calls[1],
        )

    def test_creation_keeps_a_native_type_github_applied(self) -> None:
        self.transport.responses = [
            {
                "number": 12,
                "id": 1200,
                "node_id": "NODE_12",
                "html_url": "issue-url",
                "type": {"name": "Task"},
            }
        ]

        self.service.create_issue(
            "T-1",
            {"title": "Task", "body": "", "type": "Task", "fallback_label": "type:task"},
        )

        self.assertEqual(1, len(self.transport.calls))

    def test_update_labels_an_issue_whose_type_github_silently_dropped(self) -> None:
        self.transport.responses = [{"number": 11, "type": None}, {}]

        self.service.update_issue(
            self.child,
            {
                "type": "Task",
                "fallback_label": "type:task",
                "labels": ["customer", "type:task"],
            },
        )

        self.assertEqual({"type": "Task"}, self.transport.calls[0][2])
        self.assertEqual(
            {"labels": ["customer", "type:task"]}, self.transport.calls[1][2]
        )

    def test_iteration_assignment_rejects_completed_titles_and_aliases(self) -> None:
        issue = GitHubIssueRef(
            "T-1", 11, 111, "NODE_11", "child-url", project_item_id="PITEM_1"
        )
        self.transport.responses = [
            {
                "owner": {
                    "projectV2": {
                        "id": "PROJECT_1",
                        "fields": {
                            "nodes": [
                                {
                                    "id": "FIELD_SPRINT",
                                    "name": "Sprint",
                                    "dataType": "ITERATION",
                                    "configuration": {
                                        "duration": 14,
                                        "iterations": [
                                            {"id": "ITER_10", "title": "Sprint 10"}
                                        ],
                                        "completedIterations": [
                                            {"id": "ITER_9", "title": "Sprint 9"}
                                        ],
                                    },
                                }
                            ]
                        },
                    }
                }
            }
        ]

        with self.assertRaisesRegex(GitHubApiError, "completed"):
            self.service.set_project_fields(issue, {"Sprint": "Sprint 9"})
        with self.assertRaisesRegex(GitHubApiError, "resolved"):
            self.service.set_project_fields(issue, {"Sprint": "@current"})

        self.assertEqual(1, len(self.transport.calls))

    def test_iteration_field_creation_does_not_assume_empty_configuration_initializes_schedule(self) -> None:
        self.transport.responses = [
            {
                "owner": {
                    "projectV2": {
                        "id": "PROJECT_1",
                        "fields": {"nodes": []},
                    }
                }
            },
            {},
        ]

        self.service.create_project_field(
            {
                "name": "Sprint",
                "data_type": "ITERATION",
                "start_date": "2026-09-07",
                "duration_days": 14,
            }
        )

        self.assertNotIn("iterationConfiguration", self.transport.calls[1][1]["input"])

    def test_scaffold_executor_updates_single_select_options(self) -> None:
        action = ScaffoldAction(
            "project.field.update_options",
            {
                "name": "Status",
                "field_id": "FIELD_STATUS",
                "options": [
                    {
                        "id": "todo-id",
                        "name": "Todo",
                        "color": "GRAY",
                        "description": "Existing",
                    },
                    {
                        "name": "Ready",
                        "color": "BLUE",
                        "description": "",
                    },
                ],
            },
        )

        GitHubScaffoldExecutor(self.service)(action)

        query_call = self.transport.calls[0]
        self.assertEqual("GRAPHQL", query_call[0])
        self.assertEqual("FIELD_STATUS", query_call[1]["input"]["fieldId"])
        self.assertEqual("todo-id", query_call[1]["input"]["singleSelectOptions"][0]["id"])

    def test_create_view_resolves_database_ids_and_preserves_ordered_sort(self) -> None:
        self.transport.responses = [
            {
                "owner": {
                    "projectV2": {
                        "id": "PROJECT_1",
                        "fields": {
                            "nodes": [
                                {
                                    "id": "FIELD_STATUS",
                                    "databaseId": "101",
                                    "name": "Status",
                                    "dataType": "SINGLE_SELECT",
                                    "options": [],
                                },
                                {
                                    "id": "FIELD_PRIORITY",
                                    "databaseId": "102",
                                    "name": "Priority",
                                    "dataType": "NUMBER",
                                },
                            ]
                        },
                    }
                }
            },
            {},
        ]

        self.service.create_project_view(
            {
                "name": "Kanban",
                "layout": "board",
                "filter": "is:issue is:open",
                "visible_fields": [
                    {"id": "FIELD_PRIORITY", "database_id": 102, "name": "Priority"}
                ],
                "group_by": [],
                "vertical_group_by": [
                    {"id": "FIELD_STATUS", "database_id": 101, "name": "Status"}
                ],
                "sort_by": [
                    {
                        "field": {
                            "id": "FIELD_PRIORITY",
                            "database_id": 102,
                            "name": "Priority",
                        },
                        "direction": "desc",
                    }
                ],
            }
        )

        self.assertEqual(
            {
                "name": "Kanban",
                "layout": "board",
                "filter": "is:issue is:open",
                "visible_fields": [102],
                "sort_by": [[102, "desc"]],
                "group_by": [],
                "vertical_group_by": [101],
            },
            self.transport.calls[1][2],
        )
        self.assertIn("databaseId", self.transport.graphql_queries[0])
        self.assertNotIn("fullDatabaseId", self.transport.graphql_queries[0])
        self.assertEqual(
            "/orgs/aegolius-labs/projectsV2/1/views", self.transport.calls[1][1]
        )

    def test_project_lookup_accepts_a_personal_account_owner(self) -> None:
        self.service = GitHubService(
            self.transport,
            owner="MustacheMushroom",
            repository="example",
            project_number=1,
            issue_type_mode="native_or_label",
        )
        self.transport.responses = [
            {
                "owner": {
                    "__typename": "User",
                    "projectV2": {"id": "PROJECT_1", "fields": {"nodes": []}},
                }
            },
            {},
        ]

        self.service.create_project_view(
            {
                "name": "Roadmap",
                "layout": "roadmap",
                "filter": "",
                "group_by": [],
                "vertical_group_by": [],
                "sort_by": [],
            }
        )

        query = self.transport.graphql_queries[0]
        self.assertIn("repositoryOwner(login: $owner)", query)
        self.assertIn("... on ProjectV2Owner", query)
        self.assertNotIn("organization(", query)
        # The REST views API names a user by login; a numeric ID returns 404.
        self.assertEqual(
            "/users/MustacheMushroom/projectsV2/1/views", self.transport.calls[1][1]
        )

    def test_update_view_uses_graphql_for_supported_complete_configuration(self) -> None:
        self.transport.responses = [
            {
                "owner": {
                    "projectV2": {
                        "id": "PROJECT_1",
                        "fields": {
                            "nodes": [
                                {
                                    "id": "FIELD_PRIORITY",
                                    "databaseId": "102",
                                    "name": "Priority",
                                    "dataType": "NUMBER",
                                }
                            ]
                        },
                    }
                }
            },
            {},
        ]

        GitHubScaffoldExecutor(self.service)(
            ScaffoldAction(
                "project.view.update",
                {
                    "view_id": "VIEW_BACKLOG",
                    "name": "Backlog",
                    "layout": "table",
                    "filter": "is:issue",
                    "visible_fields": [
                        {
                            "id": "FIELD_PRIORITY",
                            "database_id": 102,
                            "name": "Priority",
                        }
                    ],
                    "group_by": [],
                    "vertical_group_by": [],
                    "sort_by": [],
                },
            )
        )

        self.assertEqual(
            {
                "viewId": "VIEW_BACKLOG",
                "name": "Backlog",
                "layout": "TABLE_LAYOUT",
                "filter": "is:issue",
                "configuration": {"visibleFieldIds": ["FIELD_PRIORITY"]},
            },
            self.transport.calls[1][1]["input"],
        )

    def test_roadmap_creation_omits_inapplicable_visible_fields(self) -> None:
        self.transport.responses = [
            {
                "owner": {
                    "projectV2": {
                        "id": "PROJECT_1",
                        "fields": {"nodes": []},
                    }
                }
            },
            {},
        ]

        self.service.create_project_view(
            {
                "name": "Roadmap",
                "layout": "roadmap",
                "filter": "is:issue -status:Done",
                "visible_fields": [],
                "group_by": [],
                "vertical_group_by": [],
                "sort_by": [],
            }
        )

        request = self.transport.calls[1][2]
        self.assertNotIn("visible_fields", request)
        self.assertEqual("roadmap", request["layout"])

    def test_adding_a_sprint_sends_every_existing_one_with_its_id(self) -> None:
        preserved = {
            "id": "ITER_10",
            "title": "Sprint 10",
            "start_date": "2026-08-17",
            "duration_days": 14,
            "completed": False,
        }
        finished = {
            "id": "ITER_9",
            "title": "Sprint 9",
            "start_date": "2026-08-03",
            "duration_days": 14,
            "completed": True,
        }
        action = ScaffoldAction(
            "project.field.update_iterations",
            {
                "name": "Sprint",
                "field_id": "FIELD_SPRINT",
                "iteration_configuration": {
                    "start_date": "2026-08-03",
                    "duration_days": 14,
                    "iterations": [
                        preserved,
                        {
                            "id": None,
                            "title": "Sprint 11",
                            "start_date": "2026-08-31",
                            "duration_days": 14,
                            "completed": False,
                        },
                    ],
                    "completed_iterations": [finished],
                },
            },
            {
                "field": {
                    "iteration_configuration": {"iterations": [preserved]}
                }
            },
        )

        GitHubScaffoldExecutor(self.service)(action)

        input_value = self.transport.calls[0][1]["input"]
        self.assertEqual("FIELD_SPRINT", input_value["fieldId"])
        self.assertEqual(
            {
                "duration": 14,
                "startDate": "2026-08-03",
                "iterations": [
                    {
                        "id": "ITER_9",
                        "title": "Sprint 9",
                        "startDate": "2026-08-03",
                        "duration": 14,
                    },
                    {
                        "id": "ITER_10",
                        "title": "Sprint 10",
                        "startDate": "2026-08-17",
                        "duration": 14,
                    },
                    {"title": "Sprint 11", "startDate": "2026-08-31", "duration": 14},
                ],
            },
            input_value["iterationConfiguration"],
        )

    def test_iteration_executor_rejects_replacement_that_changes_observed_active_entry(self) -> None:
        action = ScaffoldAction(
            "project.field.update_iterations",
            {
                "field_id": "FIELD_SPRINT",
                "iteration_configuration": {
                    "start_date": "2026-08-03",
                    "duration_days": 14,
                    "iterations": [
                        {
                            "id": "ITER_10",
                            "title": "Changed",
                            "start_date": "2026-08-17",
                            "duration_days": 14,
                            "completed": False,
                        }
                    ],
                },
            },
            {
                "field": {
                    "iteration_configuration": {
                        "iterations": [
                            {
                                "id": "ITER_10",
                                "title": "Sprint 10",
                                "start_date": "2026-08-17",
                                "duration_days": 14,
                                "completed": False,
                            }
                        ]
                    }
                }
            },
        )

        with self.assertRaisesRegex(Exception, "preserve"):
            GitHubScaffoldExecutor(self.service)(action)
        self.assertEqual([], self.transport.calls)

    def test_creates_linked_organization_project_and_captures_identity(self) -> None:
        self.transport.responses = [
            {
                "createProjectV2": {
                    "projectV2": {
                        "id": "PROJECT_9",
                        "number": 9,
                        "title": "Product backlog",
                        "url": "https://github.com/orgs/aegolius-labs/projects/9",
                    }
                }
            }
        ]

        identity = self.service.create_project(
            {
                "owner_id": "ORG_1",
                "repository_id": "REPO_1",
                "title": "Product backlog",
            }
        )

        self.assertEqual(9, identity["number"])
        self.assertEqual(9, self.service.project_number)
        self.assertEqual(
            {
                "ownerId": "ORG_1",
                "repositoryId": "REPO_1",
                "title": "Product backlog",
            },
            self.transport.calls[0][1]["input"],
        )

    def test_links_selected_project_to_repository(self) -> None:
        self.service.link_project_repository(
            {"project_id": "PROJECT_9", "repository_id": "REPO_1"}
        )

        self.assertEqual(
            {"projectId": "PROJECT_9", "repositoryId": "REPO_1"},
            self.transport.calls[0][1]["input"],
        )


if __name__ == "__main__":
    unittest.main()
