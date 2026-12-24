from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .github import GitHubApiError, GitHubTransport
from .iterations import normalize_iteration_field
from .sync import extract_guid, extract_item_id
from .views import normalize_project_views


# Issues per relationship query. Each carries up to 100 dependencies, so a batch
# stays far inside GitHub's per-query node limit and costs about one point.
RELATIONSHIP_BATCH_SIZE = 50
# Issues asked for their own Project membership per request when the Project
# item list omits them (S-R29-1). Each carries up to 20 Project items with up
# to 100 field values, so the batch stays well inside GitHub's node limit.
MEMBERSHIP_BATCH_SIZE = 50
_FIELD_VALUES = """
fieldValues(first: 100) {
  nodes {
    ... on ProjectV2ItemFieldTextValue { field { ... on ProjectV2Field { name } } text }
    ... on ProjectV2ItemFieldNumberValue { field { ... on ProjectV2Field { name } } number }
    ... on ProjectV2ItemFieldSingleSelectValue {
      field { ... on ProjectV2SingleSelectField { name } } name
    }
    ... on ProjectV2ItemFieldIterationValue {
      field { ... on ProjectV2IterationField { name } } title
    }
    ... on ProjectV2ItemFieldDateValue { field { ... on ProjectV2Field { name } } date }
  }
}
"""

VIEW_GRAPHQL_FRAGMENT = """
  id number name layout filter
  configuration {
    visibleFields(first: 100) {
      nodes {
        __typename
        ... on ProjectV2Field { id databaseId name }
        ... on ProjectV2SingleSelectField { id databaseId name }
        ... on ProjectV2IterationField { id databaseId name }
        ... on ProjectV2MultiSelectField { id databaseId name }
      }
      pageInfo { hasNextPage endCursor }
    }
  }
  groupByFields(first: 100) {
    nodes {
      __typename
      ... on ProjectV2Field { id databaseId name }
      ... on ProjectV2SingleSelectField { id databaseId name }
      ... on ProjectV2IterationField { id databaseId name }
      ... on ProjectV2MultiSelectField { id databaseId name }
    }
    pageInfo { hasNextPage endCursor }
  }
  verticalGroupByFields(first: 100) {
    nodes {
      __typename
      ... on ProjectV2Field { id databaseId name }
      ... on ProjectV2SingleSelectField { id databaseId name }
      ... on ProjectV2IterationField { id databaseId name }
      ... on ProjectV2MultiSelectField { id databaseId name }
    }
    pageInfo { hasNextPage endCursor }
  }
  sortByFields(first: 100) {
    nodes {
      direction
      field {
        __typename
        ... on ProjectV2Field { id databaseId name }
        ... on ProjectV2SingleSelectField { id databaseId name }
        ... on ProjectV2IterationField { id databaseId name }
        ... on ProjectV2MultiSelectField { id databaseId name }
      }
    }
    pageInfo { hasNextPage endCursor }
  }
"""


def _scaffold_fields(project: dict[str, Any]) -> list[dict[str, Any]]:
    fields = []
    for field in (project.get("fields") or {}).get("nodes") or []:
        if not field.get("name") or not field.get("dataType"):
            continue
        if field.get("dataType") == "ITERATION":
            fields.append(normalize_iteration_field(field))
            continue
        fields.append(
            {
                "name": field["name"],
                "data_type": field["dataType"],
                "options": field.get("options", []),
                "id": field.get("id"),
                "database_id": field.get("databaseId", field.get("fullDatabaseId")),
            }
        )
    return sorted(fields, key=lambda field: str(field["name"]))


def _scaffold_views(project: dict[str, Any]) -> list[dict[str, Any]]:
    return normalize_project_views(project)


class GitHubSnapshotReader:
    """Read only the managed GitHub state needed for deterministic reconciliation."""

    def __init__(
        self,
        transport: GitHubTransport,
        *,
        owner: str,
        repository: str,
        project_number: int,
    ) -> None:
        self.transport = transport
        self.owner = owner
        self.repository = repository
        self.project_number = project_number

    @property
    def repository_path(self) -> str:
        return f"/repos/{self.owner}/{self.repository}"

    def _list_issues(self) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        page = 1
        while True:
            batch = self.transport.rest(
                "GET",
                f"{self.repository_path}/issues?state=all&per_page=100&page={page}",
            )
            if not isinstance(batch, list):
                raise GitHubApiError(200, "List issues response was not an array")
            issues.extend(issue for issue in batch if "pull_request" not in issue)
            if len(batch) < 100:
                return issues
            page += 1

    def _relationship_query(self, numbers: list[int]) -> str:
        aliases = "\n".join(
            f"i{number}: issue(number: {number}) {{ ...Relationships }}"
            for number in numbers
        )
        return f"""
            query Relationships($owner: String!, $name: String!) {{
              repository(owner: $owner, name: $name) {{
                {aliases}
              }}
            }}
            fragment Related on Issue {{
              number
              body
              repository {{ nameWithOwner }}
            }}
            fragment Relationships on Issue {{
              parent {{ ...Related }}
              blockedBy(first: 100) {{
                nodes {{ ...Related }}
                pageInfo {{ hasNextPage endCursor }}
              }}
            }}
        """

    def _remaining_blocked_by(self, number: int, cursor: str) -> list[dict[str, Any]]:
        """Page through one issue's dependencies past the first hundred."""

        dependencies: list[dict[str, Any]] = []
        while cursor:
            data = self.transport.graphql(
                """
                query BlockedBy($owner: String!, $name: String!, $number: Int!, $cursor: String) {
                  repository(owner: $owner, name: $name) {
                    issue(number: $number) {
                      blockedBy(first: 100, after: $cursor) {
                        nodes { number body repository { nameWithOwner } }
                        pageInfo { hasNextPage endCursor }
                      }
                    }
                  }
                }
                """,
                {
                    "owner": self.owner,
                    "name": self.repository,
                    "number": number,
                    "cursor": cursor,
                },
            )
            issue = ((data.get("repository") or {}).get("issue")) or {}
            connection = issue.get("blockedBy") or {}
            dependencies.extend(connection.get("nodes") or [])
            page_info = connection.get("pageInfo") or {}
            cursor = page_info.get("endCursor") if page_info.get("hasNextPage") else None
        return dependencies

    def _relationships(
        self, numbers: Iterable[int]
    ) -> dict[int, tuple[dict[str, Any] | None, list[dict[str, Any]]]]:
        """Read the parent and blocking dependencies of many issues at once.

        One GraphQL request covers a batch of issues, so the cost grows with
        batches rather than with issues. The per-issue REST reads this replaces
        cost two requests an issue and, repeated by the refresh before apply,
        capped a repository at roughly 1,200 issues an hour.
        """

        wanted = sorted({int(number) for number in numbers})
        result: dict[int, tuple[dict[str, Any] | None, list[dict[str, Any]]]] = {}
        for start in range(0, len(wanted), RELATIONSHIP_BATCH_SIZE):
            batch = wanted[start : start + RELATIONSHIP_BATCH_SIZE]
            data = self.transport.graphql(
                self._relationship_query(batch),
                {"owner": self.owner, "name": self.repository},
            )
            repository = data.get("repository")
            if not repository:
                raise GitHubApiError(
                    404, f"Repository {self.owner}/{self.repository} was not found"
                )
            for number in batch:
                issue = repository.get(f"i{number}")
                if issue is None:
                    raise GitHubApiError(404, f"Issue #{number} was not found")
                connection = issue.get("blockedBy") or {}
                dependencies = list(connection.get("nodes") or [])
                page_info = connection.get("pageInfo") or {}
                if page_info.get("hasNextPage"):
                    dependencies.extend(
                        self._remaining_blocked_by(number, page_info.get("endCursor"))
                    )
                result[number] = (issue.get("parent"), dependencies)
        return result

    def _is_foreign(self, issue: dict[str, Any]) -> bool:
        name = ((issue.get("repository") or {}).get("nameWithOwner")) or ""
        return bool(name) and name.casefold() != f"{self.owner}/{self.repository}".casefold()

    def _related(self, issue: dict[str, Any] | None) -> dict[str, Any] | None:
        """Identify a related issue by number, and by item id when it is marked.

        Both are needed: an unmanaged issue can be related to one this kit
        already manages, and only the marker says which item that is.

        GitHub relationships can cross repositories and a number means nothing
        outside its own, so an issue elsewhere keeps its repository and carries
        no item id: one manifest models one repository, and matching it by
        number would link an unrelated local issue.
        """

        if issue is None:
            return None
        if self._is_foreign(issue):
            return {
                "number": int(issue["number"]),
                "abk_id": None,
                "repository": issue["repository"]["nameWithOwner"],
            }
        return {
            "number": int(issue["number"]),
            "abk_id": self._item_id_from_issue(issue),
        }

    def _local_item_id(self, issue: dict[str, Any] | None) -> str | None:
        if issue is None or self._is_foreign(issue):
            return None
        return self._item_id_from_issue(issue)

    def _project_items(self) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        cursor: str | None = None
        while True:
            data = self.transport.graphql(
                """
                query ProjectItems($owner: String!, $number: Int!, $cursor: String) {
                  owner: repositoryOwner(login: $owner) {
                    __typename
                    ... on ProjectV2Owner {
                    projectV2(number: $number) {
                      items(first: 100, after: $cursor) {
                        nodes {
                          id
                          content {
                            ... on Issue {
                              id number
                              repository { nameWithOwner }
                            }
                          }
                          fieldValues(first: 100) {
                            nodes {
                              ... on ProjectV2ItemFieldTextValue {
                                field { ... on ProjectV2Field { name } }
                                text
                              }
                              ... on ProjectV2ItemFieldNumberValue {
                                field { ... on ProjectV2Field { name } }
                                number
                              }
                              ... on ProjectV2ItemFieldSingleSelectValue {
                                field { ... on ProjectV2SingleSelectField { name } }
                                name
                              }
                              ... on ProjectV2ItemFieldIterationValue {
                                field { ... on ProjectV2IterationField { name } }
                                title
                              }
                              ... on ProjectV2ItemFieldDateValue {
                                field { ... on ProjectV2Field { name } }
                                date
                              }
                            }
                          }
                        }
                        pageInfo { hasNextPage endCursor }
                      }
                    }
                    }
                  }
                }
                """,
                {
                    "owner": self.owner,
                    "number": self.project_number,
                    "cursor": cursor,
                },
            )
            project = (data.get("owner") or {}).get("projectV2")
            if not project:
                raise GitHubApiError(
                    404,
                    f"Project {self.owner}#{self.project_number} was not found",
                )
            connection = project.get("items") or {}
            for project_item in connection.get("nodes") or []:
                content = project_item.get("content") or {}
                repository = (content.get("repository") or {}).get("nameWithOwner")
                if repository and repository.casefold() != f"{self.owner}/{self.repository}".casefold():
                    continue
                node_id = content.get("id")
                if not node_id:
                    continue
                result[str(node_id)] = {
                    "project_item_id": project_item.get("id"),
                    "project_fields": self._field_values(project_item),
                }
            page_info = connection.get("pageInfo") or {}
            if not page_info.get("hasNextPage"):
                return result
            cursor = page_info.get("endCursor")

    @staticmethod
    def _field_values(project_item: dict[str, Any]) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        for field_value in (project_item.get("fieldValues") or {}).get("nodes") or []:
            field_name = (field_value.get("field") or {}).get("name")
            if not field_name:
                continue
            for key in ("text", "number", "name", "title", "date"):
                if field_value.get(key) is not None:
                    fields[field_name] = field_value[key]
                    break
        return fields

    def _project_workflows(self) -> list[dict[str, Any]] | None:
        """Read which built-in Project workflows are on, or None if unreadable.

        One of them closes issues, so a plan needs it to say what a Status
        change will do. It is only a warning's input: a token or server that
        cannot read it must not stop the sync.
        """

        try:
            data = self.transport.graphql(
                """
                query ProjectWorkflows($owner: String!, $number: Int!) {
                  owner: repositoryOwner(login: $owner) {
                    ... on ProjectV2Owner {
                      projectV2(number: $number) {
                        workflows(first: 100) { nodes { name enabled } }
                      }
                    }
                  }
                }
                """,
                {"owner": self.owner, "number": self.project_number},
            )
        except GitHubApiError:
            return None
        project = (data.get("owner") or {}).get("projectV2") or {}
        nodes = (project.get("workflows") or {}).get("nodes")
        if not isinstance(nodes, list):
            return None
        return sorted(
            (
                {"name": str(node["name"]), "enabled": bool(node.get("enabled"))}
                for node in nodes
                if node and node.get("name")
            ),
            key=lambda workflow: (workflow["name"], workflow["enabled"]),
        )

    def _membership_from_issues(
        self, node_ids: Iterable[str]
    ) -> dict[str, dict[str, Any]]:
        """Read Project membership from the issues the item list left out.

        GitHub's ProjectV2.items can lag behind an issue's own projectItems
        for many minutes after a write, which made a freshly added issue look
        absent and produced a false residual plan. Asking the issues settles
        it. Only issues missing from the list are asked, in batches, so a
        converged Project costs no extra request.
        """

        wanted = sorted(set(node_ids))
        result: dict[str, dict[str, Any]] = {}
        for start in range(0, len(wanted), MEMBERSHIP_BATCH_SIZE):
            batch = wanted[start : start + MEMBERSHIP_BATCH_SIZE]
            data = self.transport.graphql(
                f"""
                query ProjectMembership($ids: [ID!]!) {{
                  nodes(ids: $ids) {{
                    ... on Issue {{
                      id
                      projectItems(first: 20) {{
                        nodes {{
                          id
                          project {{
                            number
                            owner {{
                              ... on Organization {{ login }}
                              ... on User {{ login }}
                            }}
                          }}
                          {_FIELD_VALUES}
                        }}
                      }}
                    }}
                  }}
                }}
                """,
                {"ids": batch},
            )
            for issue in data.get("nodes") or []:
                if not isinstance(issue, dict) or not issue.get("id"):
                    continue
                for project_item in (issue.get("projectItems") or {}).get("nodes") or []:
                    project = project_item.get("project") or {}
                    owner = ((project.get("owner") or {}).get("login")) or ""
                    if (
                        project.get("number") != self.project_number
                        or owner.casefold() != self.owner.casefold()
                    ):
                        continue
                    result[str(issue["id"])] = {
                        "project_item_id": project_item.get("id"),
                        "project_fields": self._field_values(project_item),
                    }
                    break
        return result

    @staticmethod
    def _item_id_from_issue(issue: dict[str, Any] | None) -> str | None:
        return extract_item_id((issue or {}).get("body"))

    @staticmethod
    def _label_names(issue: dict[str, Any]) -> list[str]:
        names = []
        for label in issue.get("labels") or []:
            name = label.get("name") if isinstance(label, dict) else label
            if isinstance(name, str) and name:
                names.append(name)
        return sorted(set(names))

    @staticmethod
    def _fallback_issue_type(labels: list[str]) -> str | None:
        known = {
            "initiative": "Initiative",
            "epic": "Epic",
            "feature": "Feature",
            "story": "Story",
            "bug": "Bug",
            "task": "Task",
        }
        for label in labels:
            prefix, separator, value = label.partition(":")
            if separator and prefix.casefold() == "type":
                matched = known.get(value.casefold())
                if matched:
                    return matched
        return None

    def read_marked_issues(
        self, *, with_relationships: bool = False
    ) -> list[dict[str, Any]]:
        """Return every issue carrying the kit's marker, with its content.

        Adoption writes the marker to GitHub before the manifest records it, so
        a failure between those two steps leaves an issue that is managed as far
        as GitHub is concerned and unknown to the manifest. Reading the markers
        is what makes that state recoverable, and it costs no request beyond the
        listing the reader already performs.

        `with_relationships` adds the sub-issue parent and `blocked by` set, on
        the same terms as `read_unmanaged`: one extra batched request per 50 issues, opt-in,
        and the keys are absent entirely when it is off. Orphan recovery needs
        them to restore the structure GitHub still holds.
        """

        marked_issues = [
            issue
            for issue in sorted(self._list_issues(), key=lambda value: int(value["number"]))
            if self._item_id_from_issue(issue) is not None
        ]
        relationships = (
            self._relationships(int(issue["number"]) for issue in marked_issues)
            if with_relationships
            else {}
        )
        marked: list[dict[str, Any]] = []
        for issue in marked_issues:
            item_id = self._item_id_from_issue(issue)
            raw_type = issue.get("type")
            issue_type = raw_type.get("name") if isinstance(raw_type, dict) else raw_type
            labels = self._label_names(issue)
            if not issue_type:
                issue_type = self._fallback_issue_type(labels)
            number = int(issue["number"])
            observed = {
                "abk_id": item_id,
                "number": number,
                "title": issue.get("title", ""),
                "body": issue.get("body") or "",
                "state": str(issue.get("state", "open")),
                "labels": labels,
                "type": issue_type,
            }
            if with_relationships:
                parent, dependencies = relationships[number]
                observed.update(
                    {
                        "parent_issue": self._related(parent),
                        "blocked_by": [
                            related
                            for related in (
                                self._related(dependency)
                                for dependency in sorted(
                                    dependencies,
                                    key=lambda value: int(value["number"]),
                                )
                            )
                            if related is not None
                        ],
                    }
                )
            marked.append(observed)
        return marked

    def read_unmanaged(self, *, with_relationships: bool = False) -> list[dict[str, Any]]:
        """Return the repository issues this kit does not manage.

        Adoption has to start from what is already there, and what is already
        there is exactly the set the managed snapshot filters out.  This reads
        it without touching anything: an issue the operator never selects must
        be observed and left alone.

        `with_relationships` additionally reads each unmanaged issue's sub-issue
        parent and `blocked_by` dependencies, so an import can propose the shape
        GitHub already records instead of flattening it.  It costs one extra
        batched request per 50 unmanaged issues and is opt-in.  The relationship
        keys are absent entirely when it is off, so a consumer can tell "not
        read" from "read, and there was nothing".
        """

        unmanaged_issues = [
            issue
            for issue in sorted(self._list_issues(), key=lambda value: int(value["number"]))
            if self._item_id_from_issue(issue) is None
        ]
        relationships = (
            self._relationships(int(issue["number"]) for issue in unmanaged_issues)
            if with_relationships
            else {}
        )
        unmanaged: list[dict[str, Any]] = []
        for issue in unmanaged_issues:
            number = int(issue["number"])
            raw_type = issue.get("type")
            issue_type = raw_type.get("name") if isinstance(raw_type, dict) else raw_type
            labels = self._label_names(issue)
            if not issue_type:
                issue_type = self._fallback_issue_type(labels)
            observed = {
                "number": number,
                "node_id": str(issue["node_id"]),
                "url": str(issue.get("html_url") or issue.get("url") or ""),
                "title": issue.get("title", ""),
                "body": issue.get("body") or "",
                "state": str(issue.get("state", "open")),
                "labels": labels,
                "type": issue_type,
            }
            if with_relationships:
                parent, dependencies = relationships[number]
                observed.update(
                    {
                        "parent_issue": self._related(parent),
                        "blocked_by": [
                            related
                            for related in (
                                self._related(dependency)
                                for dependency in sorted(
                                    dependencies,
                                    key=lambda value: int(value["number"]),
                                )
                            )
                            if related is not None
                        ],
                    }
                )
            unmanaged.append(observed)
        return unmanaged

    def read(self) -> dict[str, Any]:
        all_issues = self._list_issues()
        managed = [
            issue for issue in all_issues if self._item_id_from_issue(issue) is not None
        ]
        project_items = self._project_items()
        missing = [
            str(issue["node_id"])
            for issue in managed
            if str(issue["node_id"]) not in project_items
        ]
        if missing:
            project_items.update(self._membership_from_issues(missing))
        relationships = self._relationships(int(issue["number"]) for issue in managed)
        snapshot_issues: list[dict[str, Any]] = []

        for issue in sorted(managed, key=lambda value: int(value["number"])):
            number = int(issue["number"])
            parent, dependencies = relationships[number]
            project_state = project_items.get(str(issue["node_id"]), {})
            raw_type = issue.get("type")
            issue_type = raw_type.get("name") if isinstance(raw_type, dict) else raw_type
            labels = self._label_names(issue)
            if not issue_type:
                issue_type = self._fallback_issue_type(labels)
            entry = {
                "abk_id": self._item_id_from_issue(issue),
                "number": number,
                "id": int(issue["id"]),
                "node_id": str(issue["node_id"]),
                "url": str(issue.get("html_url") or issue.get("url") or ""),
                "title": issue.get("title", ""),
                "body": issue.get("body") or "",
                "type": issue_type,
                "labels": labels,
                "state": issue.get("state"),
                "in_project": bool(project_state),
                "project_item_id": project_state.get("project_item_id"),
                "project_fields": project_state.get("project_fields", {}),
                "parent_abk_id": self._local_item_id(parent),
                "depends_on_abk_ids": sorted(
                    item_id
                    for item_id in (
                        self._local_item_id(dependency)
                        for dependency in dependencies
                    )
                    if item_id
                ),
            }
            guid = extract_guid(issue.get("body"))
            if guid:
                # Present only when the marker carries one, so snapshots of
                # repositories that never use a GUID are unchanged.
                entry["guid"] = guid
            snapshot_issues.append(entry)
        return {
            "schema_version": 1,
            "github": {
                "owner": self.owner,
                "repository": self.repository,
                "project_number": self.project_number,
            },
            "issues": snapshot_issues,
            "project_workflows": self._project_workflows(),
            # Free to report: the same listing already fetched every issue to
            # find the managed ones, so this costs no additional request. It
            # lets the observed-state evidence export (`abk observe`) report
            # how much of the repository this kit does not yet track, without
            # a second, opt-in relationship-style read.
            "unmanaged_issue_count": len(all_issues) - len(managed),
        }


class GitHubProjectDiscoveryReader:
    """Discover Project identities shallowly and hydrate at most one selection."""

    def __init__(
        self,
        transport: GitHubTransport,
        *,
        owner: str,
        repository: str,
        project_title: str | None = None,
        project_number: int | None = None,
    ) -> None:
        self.transport = transport
        self.owner = owner
        self.repository = repository
        self.project_title = project_title
        self.project_number = project_number

    def _labels(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        page = 1
        while True:
            batch = self.transport.rest(
                "GET",
                f"/repos/{self.owner}/{self.repository}/labels?per_page=100&page={page}",
            )
            if not isinstance(batch, list):
                raise GitHubApiError(200, "List labels response was not an array")
            result.extend(batch)
            if len(batch) < 100:
                return sorted(result, key=lambda label: str(label.get("name", "")))
            page += 1

    @staticmethod
    def _project_fragment() -> str:
        return """
          nodes {
            id number title url closed
          }
          pageInfo { hasNextPage endCursor }
        """

    def _selected_project(
        self, projects: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Mirror bootstrap selection enough to bound scaffold hydration to one Project."""

        active = [project for project in projects if not project.get("closed", False)]
        if self.project_number is not None:
            matches = [
                project
                for project in active
                if project.get("number") == self.project_number
                and (
                    self.project_title is None
                    or project.get("title") == self.project_title
                )
            ]
        elif self.project_title is not None:
            matches = [
                project
                for project in active
                if project.get("title") == self.project_title
            ]
        else:
            matches = [
                project
                for project in active
                if project.get("linked") is True
                or project.get("title") == self.repository
            ]
        return matches[0] if len(matches) == 1 else None

    def read(self) -> dict[str, Any]:
        data = self.transport.graphql(
            f"""
            query DiscoverProjects($owner: String!, $repository: String!) {{
              owner: repositoryOwner(login: $owner) {{
                __typename
                id
                ... on ProjectV2Owner {{
                projectsV2(first: 100, orderBy: {{field: NUMBER, direction: ASC}}) {{
                  {self._project_fragment()}
                }}
                }}
              }}
              repository(owner: $owner, name: $repository) {{
                id name
                projectsV2(first: 100) {{
                  nodes {{ id }}
                  pageInfo {{ hasNextPage endCursor }}
                }}
              }}
            }}
            """,
            {"owner": self.owner, "repository": self.repository},
        )
        account = data.get("owner")
        repository = data.get("repository")
        if not isinstance(account, dict):
            raise GitHubApiError(
                404, f"Account '{self.owner}' was not found or cannot own Projects"
            )
        if not isinstance(repository, dict):
            raise GitHubApiError(
                404, f"Repository '{self.owner}/{self.repository}' was not found"
            )

        project_connection = account.get("projectsV2") or {}
        raw_projects = list(project_connection.get("nodes") or [])
        cursor = (project_connection.get("pageInfo") or {}).get("endCursor")
        while (project_connection.get("pageInfo") or {}).get("hasNextPage"):
            page = self.transport.graphql(
                f"""
                query MoreProjects($owner: String!, $cursor: String!) {{
                  owner: repositoryOwner(login: $owner) {{
                    __typename
                    ... on ProjectV2Owner {{
                    projectsV2(first: 100, after: $cursor,
                      orderBy: {{field: NUMBER, direction: ASC}}) {{
                      {self._project_fragment()}
                    }}
                    }}
                  }}
                }}
                """,
                {"owner": self.owner, "cursor": cursor},
            )
            project_connection = (
                (page.get("owner") or {}).get("projectsV2") or {}
            )
            raw_projects.extend(project_connection.get("nodes") or [])
            cursor = (project_connection.get("pageInfo") or {}).get("endCursor")

        linked_connection = repository.get("projectsV2") or {}
        linked_ids = {
            str(node["id"])
            for node in linked_connection.get("nodes") or []
            if node.get("id")
        }
        cursor = (linked_connection.get("pageInfo") or {}).get("endCursor")
        while (linked_connection.get("pageInfo") or {}).get("hasNextPage"):
            page = self.transport.graphql(
                """
                query MoreLinkedProjects($owner: String!, $repository: String!, $cursor: String!) {
                  repository(owner: $owner, name: $repository) {
                    projectsV2(first: 100, after: $cursor) {
                      nodes { id }
                      pageInfo { hasNextPage endCursor }
                    }
                  }
                }
                """,
                {
                    "owner": self.owner,
                    "repository": self.repository,
                    "cursor": cursor,
                },
            )
            linked_connection = (page.get("repository") or {}).get("projectsV2") or {}
            linked_ids.update(
                str(node["id"])
                for node in linked_connection.get("nodes") or []
                if node.get("id")
            )
            cursor = (linked_connection.get("pageInfo") or {}).get("endCursor")

        projects = [
            {
                "id": str(project.get("id") or ""),
                "number": project.get("number"),
                "title": project.get("title"),
                "url": project.get("url"),
                "closed": bool(project.get("closed")),
                "linked": str(project.get("id")) in linked_ids,
                "fields": _scaffold_fields(project),
                "views": (
                    _scaffold_views(project)
                    if isinstance(project.get("views"), dict)
                    else []
                ),
            }
            for project in raw_projects
        ]
        try:
            projects.sort(key=lambda project: int(project["number"]))
        except (TypeError, ValueError) as exc:
            raise GitHubApiError(
                200, "Project discovery returned invalid identity"
            ) from exc
        selected = self._selected_project(projects)
        if selected is None:
            labels = self._labels()
        else:
            scaffold = GitHubScaffoldSnapshotReader(
                self.transport,
                owner=self.owner,
                repository=self.repository,
                project_number=int(selected["number"]),
            ).read()
            selected["fields"] = scaffold["fields"]
            selected["views"] = scaffold["views"]
            labels = scaffold["labels"]
        return {
            "owner": {
                "login": self.owner,
                "id": account.get("id"),
                "type": account.get("__typename"),
            },
            "repository": {"name": self.repository, "id": repository.get("id")},
            "projects": projects,
            "labels": labels,
        }


class GitHubScaffoldSnapshotReader:
    """Read Project shape and repository labels for an idempotent scaffold plan."""

    def __init__(
        self,
        transport: GitHubTransport,
        *,
        owner: str,
        repository: str,
        project_number: int,
    ) -> None:
        self.transport = transport
        self.owner = owner
        self.repository = repository
        self.project_number = project_number

    def _labels(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        page = 1
        while True:
            batch = self.transport.rest(
                "GET",
                f"/repos/{self.owner}/{self.repository}/labels?per_page=100&page={page}",
            )
            if not isinstance(batch, list):
                raise GitHubApiError(200, "List labels response was not an array")
            result.extend(batch)
            if len(batch) < 100:
                return sorted(result, key=lambda label: str(label.get("name", "")))
            page += 1

    def read(self) -> dict[str, Any]:
        data = self.transport.graphql(
            """
            query ProjectScaffold($owner: String!, $number: Int!) {
              owner: repositoryOwner(login: $owner) {
                __typename
                ... on ProjectV2Owner {
                projectV2(number: $number) {
                  fields(first: 100) {
                    nodes {
                      __typename
                      ... on ProjectV2Field { id databaseId name dataType }
                      ... on ProjectV2SingleSelectField {
                        id databaseId name dataType
                        options { id name color description }
                      }
                      ... on ProjectV2IterationField {
                        id databaseId name dataType
                        configuration {
                          duration startDay
                          iterations { id title startDate duration }
                          completedIterations { id title startDate duration }
                        }
                      }
                    }
                  }
                  views(first: 100) {
                    nodes { %s }
                    pageInfo { hasNextPage endCursor }
                  }
                }
                }
              }
            }
            """ % VIEW_GRAPHQL_FRAGMENT,
            {"owner": self.owner, "number": self.project_number},
        )
        project = (data.get("owner") or {}).get("projectV2")
        if not project:
            raise GitHubApiError(
                404,
                f"Project {self.owner}#{self.project_number} was not found",
            )
        return {
            "fields": _scaffold_fields(project),
            "views": _scaffold_views(project),
            "labels": self._labels(),
        }
