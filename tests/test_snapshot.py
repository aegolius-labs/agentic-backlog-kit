from __future__ import annotations

import json
import subprocess
import unittest
from unittest.mock import patch

from agentic_backlog_kit.github import GitHubApiError, GitHubCliTransport
from agentic_backlog_kit.scaffold import build_scaffold_plan
from agentic_backlog_kit.snapshot import (
    GitHubProjectDiscoveryReader,
    GitHubScaffoldSnapshotReader,
    GitHubSnapshotReader,
)

from tests.helpers import (
    is_membership_query,
    is_relationship_query,
    is_workflow_query,
    manifest,
    membership_data,
    relationship_data,
    workflow_data,
)


class RoutedTransport:
    def __init__(self) -> None:
        self.rest_responses: dict[tuple[str, str], object] = {}
        self.graphql_responses: list[dict] = []
        self.graphql_calls: list[tuple[str, dict]] = []
        self.relationships: dict[int, tuple] = {}
        self.memberships: dict[str, list[dict]] = {}

    def rest(self, method: str, path: str, payload=None):
        response = self.rest_responses[(method, path)]
        if isinstance(response, Exception):
            raise response
        return response

    def graphql(self, query: str, variables: dict):
        self.graphql_calls.append((query, variables))
        if is_relationship_query(query):
            return relationship_data(query, self.relationships)
        if is_membership_query(query):
            return membership_data(variables, self.memberships)
        if is_workflow_query(query):
            return workflow_data(("Item closed", True), ("Auto-close issue", False))
        return self.graphql_responses.pop(0)


class SnapshotReaderTests(unittest.TestCase):
    def test_cli_route_reads_an_unparented_issue(self) -> None:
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
            "owner": {
                "projectV2": {
                    "items": {
                        "nodes": [],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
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
                return subprocess.CompletedProcess(
                    command, 0, json.dumps({"data": project}), ""
                )
            raise AssertionError(f"unexpected gh path: {path}")

        with patch("agentic_backlog_kit.github.subprocess.run", side_effect=run):
            snapshot = GitHubSnapshotReader(
                GitHubCliTransport("gh"),
                owner="aegolius-labs",
                repository="example",
                project_number=1,
            ).read()

        self.assertEqual(1, len(snapshot["issues"]))
        self.assertIsNone(snapshot["issues"][0]["parent_abk_id"])

    def test_reads_managed_issues_relationships_and_project_fields(self) -> None:
        transport = RoutedTransport()
        issues_path = "/repos/aegolius-labs/example/issues?state=all&per_page=100&page=1"
        base = {
            "id": 101,
            "node_id": "NODE_1",
            "number": 1,
            "html_url": "issue-1",
            "title": "Base",
            "body": "<!-- agentic-backlog-kit:id=T-BASE;schema=1 -->",
            "state": "open",
            "type": None,
            "labels": [{"name": "customer"}, {"name": "type:task"}],
        }
        value = {
            "id": 102,
            "node_id": "NODE_2",
            "number": 2,
            "html_url": "issue-2",
            "title": "Value",
            "body": "<!-- agentic-backlog-kit:id=T-VALUE;schema=1 -->",
            "state": "open",
            "type": {"name": "Task"},
        }
        transport.rest_responses[("GET", issues_path)] = [base, value]
        transport.relationships = {2: (base, [base])}
        transport.graphql_responses = [
            {
                "owner": {
                    "projectV2": {
                        "items": {
                            "nodes": [
                                {
                                    "id": "PITEM_2",
                                    "content": {"id": "NODE_2", "number": 2, "repository": {"nameWithOwner": "aegolius-labs/example"}},
                                    "fieldValues": {
                                        "nodes": [
                                            {"field": {"name": "Status"}, "name": "Ready"},
                                            {"field": {"name": "Effort"}, "number": 3.0},
                                        ]
                                    },
                                }
                            ],
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        }
                    }
                }
            }
        ]

        snapshot = GitHubSnapshotReader(
            transport,
            owner="aegolius-labs",
            repository="example",
            project_number=1,
        ).read()

        by_id = {issue["abk_id"]: issue for issue in snapshot["issues"]}
        self.assertEqual("T-BASE", by_id["T-VALUE"]["parent_abk_id"])
        self.assertEqual(["T-BASE"], by_id["T-VALUE"]["depends_on_abk_ids"])
        self.assertEqual("Ready", by_id["T-VALUE"]["project_fields"]["Status"])
        self.assertTrue(by_id["T-VALUE"]["in_project"])
        self.assertFalse(by_id["T-BASE"]["in_project"])
        self.assertEqual("Task", by_id["T-BASE"]["type"])
        self.assertEqual(["customer", "type:task"], by_id["T-BASE"]["labels"])
        self.assertEqual(
            [
                {"name": "Auto-close issue", "enabled": False},
                {"name": "Item closed", "enabled": True},
            ],
            snapshot["project_workflows"],
        )


class UnmanagedReaderTests(unittest.TestCase):
    """Issue #63 - relationships cost two reads per issue, so they are opt-in."""

    ISSUES_PATH = "/repos/aegolius-labs/example/issues?state=all&per_page=100&page=1"

    def _reader(self, transport: RoutedTransport) -> GitHubSnapshotReader:
        return GitHubSnapshotReader(
            transport,
            owner="aegolius-labs",
            repository="example",
            project_number=1,
        )

    def _issue(self, number: int, body: str = "") -> dict:
        return {
            "id": 100 + number,
            "node_id": f"NODE_{number}",
            "number": number,
            "html_url": f"issue-{number}",
            "title": f"Issue {number}",
            "body": body,
            "state": "open",
            "type": {"name": "Task"},
            "labels": [],
        }

    def test_reads_no_relationship_requests_by_default(self) -> None:
        transport = RoutedTransport()
        transport.rest_responses = {("GET", self.ISSUES_PATH): [self._issue(7)]}

        unmanaged = self._reader(transport).read_unmanaged()

        self.assertEqual(1, len(unmanaged))
        self.assertNotIn("parent_issue", unmanaged[0])
        self.assertNotIn("blocked_by", unmanaged[0])

    def test_reads_the_parent_and_dependencies_when_asked(self) -> None:
        transport = RoutedTransport()
        managed = self._issue(
            5, body="<!-- agentic-backlog-kit:id=T-PARENT;schema=1 -->"
        )
        transport.rest_responses = {("GET", self.ISSUES_PATH): [self._issue(7)]}
        transport.relationships = {7: (managed, [self._issue(6)])}

        unmanaged = self._reader(transport).read_unmanaged(with_relationships=True)

        self.assertEqual(
            {"number": 5, "abk_id": "T-PARENT"}, unmanaged[0]["parent_issue"]
        )
        self.assertEqual([{"number": 6, "abk_id": None}], unmanaged[0]["blocked_by"])

    def test_an_unparented_issue_reports_no_parent(self) -> None:
        transport = RoutedTransport()
        transport.rest_responses = {("GET", self.ISSUES_PATH): [self._issue(7)]}

        unmanaged = self._reader(transport).read_unmanaged(with_relationships=True)

        self.assertIsNone(unmanaged[0]["parent_issue"])
        self.assertEqual([], unmanaged[0]["blocked_by"])

    def test_marked_issues_read_no_relationship_requests_by_default(self) -> None:
        transport = RoutedTransport()
        transport.rest_responses = {
            ("GET", self.ISSUES_PATH): [
                self._issue(7, body="<!-- agentic-backlog-kit:id=T-ONE;schema=1 -->")
            ]
        }

        marked = self._reader(transport).read_marked_issues()

        self.assertEqual(["T-ONE"], [issue["abk_id"] for issue in marked])
        self.assertNotIn("parent_issue", marked[0])

    def test_marked_issues_carry_relationships_when_asked(self) -> None:
        transport = RoutedTransport()
        parent = self._issue(
            5, body="<!-- agentic-backlog-kit:id=T-PARENT;schema=1 -->"
        )
        transport.rest_responses = {
            ("GET", self.ISSUES_PATH): [
                self._issue(7, body="<!-- agentic-backlog-kit:id=T-ONE;schema=1 -->")
            ],
        }
        transport.relationships = {7: (parent, [])}

        marked = self._reader(transport).read_marked_issues(with_relationships=True)

        self.assertEqual(
            {"number": 5, "abk_id": "T-PARENT"}, marked[0]["parent_issue"]
        )
        self.assertEqual([], marked[0]["blocked_by"])

    def test_a_managed_issue_is_never_offered_for_adoption(self) -> None:
        transport = RoutedTransport()
        transport.rest_responses = {
            ("GET", self.ISSUES_PATH): [
                self._issue(7, body="<!-- agentic-backlog-kit:id=T-ONE;schema=1 -->")
            ]
        }

        self.assertEqual(
            [], self._reader(transport).read_unmanaged(with_relationships=True)
        )


class ProjectDiscoveryReaderTests(unittest.TestCase):
    def test_discovers_shallow_projects_then_hydrates_only_selected_project(self) -> None:
        transport = RoutedTransport()
        transport.graphql_responses = [
            {
                "owner": {
                    "id": "ORG_1",
                    "projectsV2": {
                        "nodes": [
                            {
                                "id": "PROJECT_2",
                                "number": 2,
                                "title": "First",
                                "url": "url-2",
                                "closed": False,
                            },
                            {
                                "id": "PROJECT_7",
                                "number": 7,
                                "title": "Selected",
                                "url": "url-7",
                                "closed": False,
                            },
                        ],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
                "repository": {
                    "id": "REPO_1",
                    "name": "example",
                    "projectsV2": {
                        "nodes": [{"id": "PROJECT_7"}],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
            },
            {
                "owner": {
                    "projectV2": {
                        "fields": {
                            "nodes": [
                                {
                                    "id": "FIELD_EFFORT",
                                    "databaseId": 42,
                                    "name": "Effort",
                                    "dataType": "NUMBER",
                                }
                            ]
                        },
                        "views": {"nodes": []},
                    }
                }
            },
        ]
        transport.rest_responses[
            ("GET", "/repos/aegolius-labs/example/labels?per_page=100&page=1")
        ] = []

        result = GitHubProjectDiscoveryReader(
            transport,
            owner="aegolius-labs",
            repository="example",
            project_number=7,
        ).read()

        discovery_query, discovery_variables = transport.graphql_calls[0]
        self.assertNotIn("fields(first:", discovery_query)
        self.assertNotIn("views(first:", discovery_query)
        self.assertNotIn("visibleFields(first:", discovery_query)
        self.assertEqual(
            {"owner": "aegolius-labs", "repository": "example"},
            discovery_variables,
        )
        hydration_query, hydration_variables = transport.graphql_calls[1]
        self.assertIn("query ProjectScaffold", hydration_query)
        self.assertEqual(
            {"owner": "aegolius-labs", "number": 7}, hydration_variables
        )
        self.assertEqual([], result["projects"][0]["fields"])
        self.assertEqual("Effort", result["projects"][1]["fields"][0]["name"])
        self.assertEqual([], result["projects"][1]["views"])

    def test_normalizes_full_iteration_configuration(self) -> None:
        transport = RoutedTransport()
        transport.graphql_responses = [
            {
                "owner": {
                    "id": "ORG_1",
                    "projectsV2": {
                        "nodes": [
                            {
                                "id": "PROJECT_2",
                                "number": 2,
                                "title": "First",
                                "url": "url-2",
                                "closed": False,
                                "fields": {
                                    "nodes": [
                                        {
                                            "id": "FIELD_SPRINT",
                                            "databaseId": 42,
                                            "name": "Sprint",
                                            "dataType": "ITERATION",
                                            "configuration": {
                                                "duration": 14,
                                                "startDay": 1,
                                                "iterations": [
                                                    {
                                                        "id": "ITER_10",
                                                        "title": "Sprint 10",
                                                        "startDate": "2026-08-17",
                                                        "duration": 14,
                                                    }
                                                ],
                                                "completedIterations": [],
                                            },
                                        }
                                    ]
                                },
                                "views": {"nodes": []},
                            }
                        ],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
                "repository": {
                    "id": "REPO_1",
                    "projectsV2": {
                        "nodes": [],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
            }
        ]
        transport.rest_responses[
            ("GET", "/repos/aegolius-labs/example/labels?per_page=100&page=1")
        ] = []

        result = GitHubProjectDiscoveryReader(
            transport, owner="aegolius-labs", repository="example"
        ).read()

        field = result["projects"][0]["fields"][0]
        self.assertEqual("2026-08-17", field["iteration_configuration"]["start_date"])
        self.assertEqual("ITER_10", field["iteration_configuration"]["iterations"][0]["id"])
        # Responses captured from the legacy deep discovery query remain parseable,
        # even though current discovery no longer requests nested scaffold state.
        self.assertNotIn("fields(first:", transport.graphql_calls[0][0])

    def test_reads_sorted_projects_and_marks_repository_links(self) -> None:
        transport = RoutedTransport()
        transport.graphql_responses = [
            {
                "owner": {
                    "id": "ORG_1",
                    "projectsV2": {
                        "nodes": [
                            {
                                "id": "PROJECT_7",
                                "number": 7,
                                "title": "Later",
                                "url": "url-7",
                                "closed": False,
                                "fields": {"nodes": []},
                                "views": {"nodes": []},
                            },
                            {
                                "id": "PROJECT_2",
                                "number": 2,
                                "title": "First",
                                "url": "url-2",
                                "closed": False,
                                "fields": {"nodes": []},
                                "views": {"nodes": []},
                            },
                        ],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
                "repository": {
                    "id": "REPO_1",
                    "projectsV2": {
                        "nodes": [{"id": "PROJECT_7"}],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
            },
            {
                "owner": {
                    "projectV2": {
                        "fields": {"nodes": []},
                        "views": {"nodes": []},
                    }
                }
            },
        ]
        transport.rest_responses[
            ("GET", "/repos/aegolius-labs/example/labels?per_page=100&page=1")
        ] = []

        result = GitHubProjectDiscoveryReader(
            transport, owner="aegolius-labs", repository="example"
        ).read()

        self.assertEqual([2, 7], [entry["number"] for entry in result["projects"]])
        self.assertFalse(result["projects"][0]["linked"])
        self.assertTrue(result["projects"][1]["linked"])
        self.assertEqual("ORG_1", result["owner"]["id"])

    def test_discovers_projects_owned_by_a_personal_account(self) -> None:
        transport = RoutedTransport()
        transport.graphql_responses = [
            {
                "owner": {
                    "__typename": "User",
                    "id": "USER_1",
                    "projectsV2": {
                        "nodes": [],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
                "repository": {
                    "id": "REPO_1",
                    "projectsV2": {
                        "nodes": [],
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                    },
                },
            },
        ]
        transport.rest_responses[
            ("GET", "/repos/MustacheMushroom/example/labels?per_page=100&page=1")
        ] = []

        result = GitHubProjectDiscoveryReader(
            transport, owner="MustacheMushroom", repository="example"
        ).read()

        self.assertEqual(
            {"login": "MustacheMushroom", "id": "USER_1", "type": "User"},
            result["owner"],
        )
        self.assertIn("repositoryOwner(login: $owner)", transport.graphql_calls[0][0])
        self.assertNotIn("organization(", transport.graphql_calls[0][0])


class ScaffoldSnapshotReaderTests(unittest.TestCase):
    def test_reads_empty_github_iteration_configuration_without_fabricating_schedule(self) -> None:
        transport = RoutedTransport()
        transport.graphql_responses = [
            {
                "owner": {
                    "projectV2": {
                        "fields": {
                            "nodes": [
                                {
                                    "id": "FIELD_SPRINT",
                                    "databaseId": 103,
                                    "name": "Sprint",
                                    "dataType": "ITERATION",
                                    "configuration": {
                                        "duration": 14,
                                        "iterations": [],
                                        "completedIterations": [],
                                    },
                                }
                            ]
                        },
                        "views": {"nodes": []},
                    }
                }
            }
        ]
        transport.rest_responses[
            ("GET", "/repos/aegolius-labs/example/labels?per_page=100&page=1")
        ] = []

        snapshot = GitHubScaffoldSnapshotReader(
            transport,
            owner="aegolius-labs",
            repository="example",
            project_number=1,
        ).read()

        field = snapshot["fields"][0]
        self.assertEqual("FIELD_SPRINT", field["id"])
        self.assertIsNone(field["iteration_configuration"]["start_date"])
        self.assertEqual([], field["iteration_configuration"]["iterations"])

    def test_direct_api_zero_duration_snapshot_is_usable_by_scaffold_plan(self) -> None:
        transport = RoutedTransport()
        transport.graphql_responses = [
            {
                "owner": {
                    "projectV2": {
                        "fields": {
                            "nodes": [
                                {
                                    "id": "FIELD_SPRINT",
                                    "databaseId": 103,
                                    "name": "Sprint",
                                    "dataType": "ITERATION",
                                    "configuration": {
                                        "duration": 0,
                                        "startDay": 1,
                                        "iterations": [],
                                        "completedIterations": [],
                                    },
                                }
                            ]
                        },
                        "views": {"nodes": []},
                    }
                }
            }
        ]
        transport.rest_responses[
            ("GET", "/repos/aegolius-labs/example/labels?per_page=100&page=1")
        ] = []

        snapshot = GitHubScaffoldSnapshotReader(
            transport,
            owner="aegolius-labs",
            repository="example",
            project_number=1,
        ).read()
        data = manifest()
        data["workflow"]["iteration"] = {
            "field": "Sprint",
            "start_date": "2026-09-07",
            "duration_days": 14,
        }

        plan = build_scaffold_plan(data, snapshot)

        self.assertFalse(
            any(
                action.kind == "project.field.create"
                and action.payload["name"] == "Sprint"
                for action in plan.actions
            )
        )

    def test_reads_complete_view_configuration_with_field_identities(self) -> None:
        transport = RoutedTransport()
        status = {
            "id": "FIELD_STATUS",
            "databaseId": "101",
            "name": "Status",
        }
        priority = {
            "id": "FIELD_PRIORITY",
            "databaseId": "102",
            "name": "Priority",
        }
        transport.graphql_responses = [
            {
                "owner": {
                    "projectV2": {
                        "fields": {
                            "nodes": [
                                {
                                    "id": "FIELD_SPRINT",
                                    "databaseId": "103",
                                    "name": "Sprint",
                                    "dataType": "ITERATION",
                                    "configuration": {
                                        "duration": 14,
                                        "startDay": 1,
                                        "iterations": [
                                            {
                                                "id": "ITER_1",
                                                "title": "Sprint 1",
                                                "startDate": "2026-08-17",
                                                "duration": 14,
                                            }
                                        ],
                                        "completedIterations": [],
                                    },
                                }
                            ]
                        },
                        "views": {
                            "nodes": [
                                {
                                    "id": "VIEW_BACKLOG",
                                    "number": 1,
                                    "name": "Backlog",
                                    "layout": "TABLE_LAYOUT",
                                    "filter": "is:issue",
                                    "configuration": {
                                        "visibleFields": {
                                            "nodes": [status, priority],
                                            "pageInfo": {"hasNextPage": False},
                                        }
                                    },
                                    "groupByFields": {
                                        "nodes": [],
                                        "pageInfo": {"hasNextPage": False},
                                    },
                                    "verticalGroupByFields": {
                                        "nodes": [],
                                        "pageInfo": {"hasNextPage": False},
                                    },
                                    "sortByFields": {
                                        "nodes": [
                                            {"field": priority, "direction": "DESC"}
                                        ],
                                        "pageInfo": {"hasNextPage": False},
                                    },
                                }
                            ]
                        },
                    }
                }
            }
        ]
        transport.rest_responses[
            ("GET", "/repos/aegolius-labs/example/labels?per_page=100&page=1")
        ] = []

        snapshot = GitHubScaffoldSnapshotReader(
            transport,
            owner="aegolius-labs",
            repository="example",
            project_number=1,
        ).read()

        view = snapshot["views"][0]
        self.assertEqual("VIEW_BACKLOG", view["id"])
        self.assertEqual(["Status", "Priority"], [entry["name"] for entry in view["visible_fields"]])
        self.assertEqual(102, view["sort_by"][0]["field"]["database_id"])
        self.assertEqual("desc", view["sort_by"][0]["direction"])
        iteration_field = snapshot["fields"][0]
        self.assertEqual(103, iteration_field["database_id"])
        self.assertEqual(
            "ITER_1",
            iteration_field["iteration_configuration"]["iterations"][0]["id"],
        )
        self.assertIn("databaseId", transport.graphql_calls[0][0])
        self.assertNotIn("fullDatabaseId", transport.graphql_calls[0][0])


if __name__ == "__main__":
    unittest.main()
