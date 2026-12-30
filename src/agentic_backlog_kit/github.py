from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .capabilities import ALL_CAPABILITIES
from .manifest import ManifestError
from .scaffold import ScaffoldAction
from .sync import SyncAction


API_VERSION = "2026-03-10"
_PARENT_ABSENCE_MESSAGES = frozenset(
    {
        "No parent issue found (HTTP 404)",
        "gh: No parent issue found (HTTP 404)",
    }
)


_ISSUE_WRITE_PATH = re.compile(r"^/?repos/[^/]+/[^/]+/issues(?:/\d+)?$")
_UNPROCESSABLE_MESSAGE = re.compile(r"\(HTTP 422\)")


_REPORTED_STATUS = re.compile(r"\(HTTP (\d{3})\)")


def _cli_error_status(method: str, path: str, message: str) -> int | None:
    """Recover the HTTP status ``gh api`` reports only inside its diagnostic.

    ``gh api`` exits 1 for every API failure and leaves the real status in its
    stderr text.  Callers branch on status to tell a recoverable failure from a
    fatal one and to explain a failure to the operator, so an exit code in its
    place makes the CLI route behave differently from the direct API route for
    the same request - which is precisely the peer-route claim R13 exists to
    hold up.

    The reported status is taken as the status, with one deliberate exception.
    A 404 is only mapped for the exact endpoint and message pair that means an
    issue simply has no parent, because ``GET .../parent`` also returns 404
    when the issue itself is absent, and the snapshot reader treats a 404 there
    as "no parent".  Conflating those two would turn a missing issue into a
    silent success, so any other 404 keeps its exit code and stays fatal.
    """

    if (
        method.upper() == "GET"
        and path.endswith("/parent")
        and message in _PARENT_ABSENCE_MESSAGES
    ):
        return 404
    match = _REPORTED_STATUS.search(message)
    if match:
        status = int(match.group(1))
        return None if status == 404 else status
    return None


class GitHubAccessError(RuntimeError):
    """No usable route to GitHub: neither `gh` nor a token is available."""


class GitHubApiError(RuntimeError):
    def __init__(
        self,
        status: int,
        message: str,
        *,
        headers: dict[str, str] | None = None,
        rate_limited: bool = False,
    ) -> None:
        super().__init__(f"GitHub API error {status}: {message}")
        self.status = status
        self.message = message
        self.headers = {key.lower(): value for key, value in (headers or {}).items()}
        self.rate_limited = rate_limited


class GitHubTransport(Protocol):
    def rest(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any: ...

    def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]: ...


# GitHub asks for at least a minute before retrying a secondary rate limit
# that names no wait, and exponentially longer on each repeat.
SECONDARY_RATE_LIMIT_WAIT = 60.0
DEFAULT_RATE_LIMIT_WAIT_BUDGET = 300.0
DEFAULT_RATE_LIMIT_ATTEMPTS = 5


def is_rate_limited(error: GitHubApiError) -> bool:
    """Tell a definite rate-limit refusal apart from every other failure.

    A 403 is a rate limit only when GitHub says so, in its message or by
    reporting no remaining quota; any other 403 is a permission failure.
    """

    if error.rate_limited or error.status == 429:
        return True
    if error.status != 403:
        return False
    return (
        error.headers.get("x-ratelimit-remaining") == "0"
        or "rate limit" in error.message.lower()
    )


def rate_limit_wait(error: GitHubApiError, now: float, attempt: int) -> float | None:
    """Return how long GitHub asked us to wait, or None when it did not refuse.

    `retry-after` wins, then the quota reset of an exhausted primary limit,
    then GitHub's documented one-minute floor, doubled on each repeat.
    """

    if not is_rate_limited(error):
        return None
    retry_after = error.headers.get("retry-after", "").strip()
    if retry_after.isdigit():
        return max(float(retry_after), 1.0)
    reset = error.headers.get("x-ratelimit-reset", "").strip()
    if error.headers.get("x-ratelimit-remaining") == "0" and reset.isdigit():
        return max(float(reset) - now, 0.0) + 1.0
    return SECONDARY_RATE_LIMIT_WAIT * 2**attempt


def _report_wait(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


class RateLimitBudget:
    """Retry rate-limited requests within one bounded total wait per run.

    Only a request GitHub definitely refused is retried. A rate-limit response
    is a refusal before any work is done, so repeating it cannot repeat a write.
    A timeout, a dropped connection or a server error leaves a write's outcome
    unknown, and those are never retried here: the executor fails the action,
    journals it, and the next plan re-reads state before anything is resent.

    A wait that would overrun the budget is not started, so the run fails at
    once with the existing rate-limit hint instead of sleeping and then failing.
    """

    def __init__(
        self,
        *,
        max_total_wait: float = DEFAULT_RATE_LIMIT_WAIT_BUDGET,
        max_attempts: int = DEFAULT_RATE_LIMIT_ATTEMPTS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
        report: Callable[[str], None] = _report_wait,
    ) -> None:
        self.max_total_wait = max_total_wait
        self.max_attempts = max_attempts
        self.sleep = sleep
        self.clock = clock
        self.report = report
        self.waited = 0.0

    def call(self, send: Callable[[], Any]) -> Any:
        attempt = 0
        while True:
            try:
                return send()
            except GitHubApiError as error:
                wait = rate_limit_wait(error, self.clock(), attempt)
                if (
                    wait is None
                    or attempt + 1 >= self.max_attempts
                    or self.waited + wait > self.max_total_wait
                ):
                    raise
                self.report(
                    f"GitHub rate limit ({error.status}); waiting {wait:.0f}s "
                    f"before retry {attempt + 1} of {self.max_attempts - 1}."
                )
                self.sleep(wait)
                self.waited += wait
                attempt += 1


def _graphql_data(response: Any, headers: dict[str, str]) -> dict[str, Any]:
    errors = response.get("errors") if isinstance(response, dict) else None
    data = response.get("data") if isinstance(response, dict) else None
    if errors:
        message = "; ".join(str(error.get("message", error)) for error in errors)
        # GraphQL reports an exhausted point budget as HTTP 200. It is a
        # refusal only when nothing ran, so a partial result is never retried.
        refused = data is None and all(
            isinstance(error, dict) and error.get("type") == "RATE_LIMITED"
            for error in errors
        )
        raise GitHubApiError(
            200, f"GraphQL: {message}", headers=headers, rate_limited=refused
        )
    if not isinstance(data, dict):
        raise GitHubApiError(200, "GraphQL response did not contain data")
    return data


class GitHubHttpTransport:
    """Direct GraphQL/REST access over the standard library.

    This is a peer of the CLI route, not a fallback for environments that lack
    it. Both are proven complete over the Projects surface and both run the
    same plan, digest, apply, receipt and verification contract.
    """

    route = "api"
    capabilities = ALL_CAPABILITIES

    def __init__(
        self,
        token: str,
        *,
        api_url: str = "https://api.github.com",
        timeout: float = 30.0,
        rate_limit: RateLimitBudget | None = None,
    ) -> None:
        if not token:
            raise ValueError("A GitHub token is required")
        self.token = token
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout
        self.rate_limit = rate_limit or RateLimitBudget()

    def _send(
        self, method: str, path: str, payload: dict[str, Any] | None
    ) -> tuple[Any, dict[str, str]]:
        body = (
            json.dumps(payload, separators=(",", ":")).encode("utf-8")
            if payload is not None
            else None
        )
        request = Request(
            f"{self.api_url}/{path.lstrip('/')}",
            data=body,
            method=method.upper(),
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "agentic-backlog-kit/0.1",
                "X-GitHub-Api-Version": API_VERSION,
            },
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                headers = dict(getattr(response, "headers", None) or {})
                return (json.loads(raw.decode("utf-8")) if raw else {}), headers
        except HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                message = json.loads(raw).get("message", raw)
            except json.JSONDecodeError:
                message = raw
            raise GitHubApiError(
                exc.code, message or exc.reason, headers=dict(exc.headers or {})
            ) from exc
        except URLError as exc:
            raise GitHubApiError(0, str(exc.reason)) from exc

    def rest(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        return self.rest_with_headers(method, path, payload)[0]

    def rest_with_headers(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> tuple[Any, dict[str, str]]:
        return self.rate_limit.call(lambda: self._send(method, path, payload))

    def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        def send() -> dict[str, Any]:
            response, headers = self._send(
                "POST", "/graphql", {"query": query, "variables": variables}
            )
            return _graphql_data(response, headers)

        return self.rate_limit.call(send)


_CLI_STATUS_LINE = re.compile(r"^HTTP/\S+ (\d{3})")


def _split_included(output: str) -> tuple[int | None, dict[str, str], str]:
    """Separate `gh api --include` output into status, headers and body.

    Output that does not start with a status line is taken as a bare body, so
    a `gh` that omits the headers degrades to status-less parsing, not failure.
    """

    match = _CLI_STATUS_LINE.match(output)
    if not match:
        return None, {}, output
    head, _, body = output.replace("\r\n", "\n").partition("\n\n")
    headers: dict[str, str] = {}
    for line in head.split("\n")[1:]:
        name, separator, value = line.partition(":")
        if separator:
            headers[name.strip().lower()] = value.strip()
    return int(match.group(1)), headers, body


class GitHubCliTransport:
    """Use an authenticated `gh` session without exposing its token to this process.

    A peer of the direct API route; see :class:`GitHubHttpTransport`.
    """

    route = "gh"
    capabilities = ALL_CAPABILITIES

    def __init__(
        self, executable: str = "gh", *, rate_limit: RateLimitBudget | None = None
    ) -> None:
        self.executable = executable
        self.rate_limit = rate_limit or RateLimitBudget()

    def _send(
        self, method: str, path: str, payload: dict[str, Any] | None
    ) -> tuple[Any, dict[str, str]]:
        # --include is what exposes `retry-after` and the quota reset; without
        # it the CLI route could only guess at a wait the API route is told.
        command = [
            self.executable,
            "api",
            "--method",
            method.upper(),
            path.lstrip("/"),
            "--header",
            f"X-GitHub-Api-Version: {API_VERSION}",
            "--include",
        ]
        stdin = None
        if payload is not None:
            command.extend(["--input", "-"])
            stdin = json.dumps(payload, separators=(",", ":"))
        result = subprocess.run(
            command,
            input=stdin,
            # GitHub answers in UTF-8. Without this, Windows decodes the answer
            # with its legacy code page and corrupts every accented title.
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        reported, headers, body = _split_included(result.stdout or "")
        if result.returncode != 0:
            message = result.stderr.strip() or "gh api failed"
            status = _cli_error_status(method, path, message)
            if status is None and reported in (403, 429):
                status = reported
            raise GitHubApiError(
                result.returncode if status is None else status,
                message,
                headers=headers,
            )
        if not body.strip():
            return {}, headers
        try:
            return json.loads(body), headers
        except json.JSONDecodeError as exc:
            raise GitHubApiError(result.returncode, "gh api returned invalid JSON") from exc

    def rest(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        return self.rest_with_headers(method, path, payload)[0]

    def rest_with_headers(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> tuple[Any, dict[str, str]]:
        return self.rate_limit.call(lambda: self._send(method, path, payload))

    def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        def send() -> dict[str, Any]:
            response, headers = self._send(
                "POST", "graphql", {"query": query, "variables": variables}
            )
            return _graphql_data(response, headers)

        return self.rate_limit.call(send)


@dataclass(frozen=True, slots=True)
class GitHubIssueRef:
    item_id: str
    number: int
    database_id: int
    node_id: str
    url: str
    project_item_id: str | None = None


def _type_dropped(response: Any, requested: str) -> bool:
    """Whether GitHub accepted an issue write but left its native type unset.

    A repository whose owner defines no issue types, such as one owned by a
    personal account, answers a write that names a type with 2xx and silently
    ignores the type rather than rejecting it with 422. Only a response that
    names the requested type proves it applied. A repository with no issue
    types omits the `type` field altogether, which counts as dropped too.
    Anything that does not describe an issue is left alone.
    """

    if not isinstance(response, dict) or "number" not in response:
        return False
    current = response.get("type")
    name = current.get("name") if isinstance(current, dict) else current
    return name != requested


class GitHubService:
    """High-level GitHub mutations used by the reviewed sync-plan executor."""

    def __init__(
        self,
        transport: GitHubTransport,
        *,
        owner: str,
        repository: str,
        project_number: int,
        issue_type_mode: str = "native_or_label",
    ) -> None:
        self.transport = transport
        self.owner = owner
        self.repository = repository
        self.project_number = project_number
        self.issue_type_mode = issue_type_mode
        self._project_id: str | None = None
        self._project_fields: dict[str, dict[str, Any]] | None = None
        self._owner_views_path: str | None = None
        self._project_items: dict[str, str] = {}

    @property
    def repository_path(self) -> str:
        return f"/repos/{self.owner}/{self.repository}"

    def use_project(self, identity: dict[str, Any]) -> None:
        """Bind later mutations to an already reviewed Project identity."""

        try:
            number = int(identity["number"])
            project_id = str(identity["id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ManifestError("Project identity is incomplete") from exc
        if number < 1 or not project_id:
            raise ManifestError("Project identity is incomplete")
        self.project_number = number
        self._project_id = project_id
        self._project_fields = None
        self._project_items = {}

    def create_project(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = self.transport.graphql(
            """
            mutation CreateProject($input: CreateProjectV2Input!) {
              createProjectV2(input: $input) {
                projectV2 { id number title url }
              }
            }
            """,
            {
                "input": {
                    "ownerId": payload["owner_id"],
                    "repositoryId": payload["repository_id"],
                    "title": payload["title"],
                }
            },
        )
        project = (data.get("createProjectV2") or {}).get("projectV2")
        if not isinstance(project, dict):
            raise GitHubApiError(200, "Project creation did not return its identity")
        identity = {
            "id": str(project.get("id") or ""),
            "number": project.get("number"),
            "title": str(project.get("title") or ""),
            "url": str(project.get("url") or ""),
        }
        self.use_project(identity)
        return identity

    def link_project_repository(self, payload: dict[str, Any]) -> None:
        self.transport.graphql(
            """
            mutation LinkProjectRepository($input: LinkProjectV2ToRepositoryInput!) {
              linkProjectV2ToRepository(input: $input) { repository { id } }
            }
            """,
            {
                "input": {
                    "projectId": payload["project_id"],
                    "repositoryId": payload["repository_id"],
                }
            },
        )

    @staticmethod
    def _issue_ref(item_id: str, response: dict[str, Any]) -> GitHubIssueRef:
        try:
            return GitHubIssueRef(
                item_id=item_id,
                number=int(response["number"]),
                database_id=int(response["id"]),
                node_id=str(response["node_id"]),
                url=str(response.get("html_url") or response["url"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise GitHubApiError(200, "Issue response omitted required identity fields") from exc

    def create_issue(self, item_id: str, payload: dict[str, Any]) -> GitHubIssueRef:
        request_payload = {
            "title": payload["title"],
            "body": payload.get("body", ""),
        }
        if self.issue_type_mode == "labels":
            request_payload["labels"] = [payload["fallback_label"]]
        else:
            request_payload["type"] = payload["type"]
        try:
            response = self.transport.rest(
                "POST", f"{self.repository_path}/issues", request_payload
            )
        except GitHubApiError as exc:
            if self.issue_type_mode != "native_or_label" or exc.status != 422:
                raise
            request_payload.pop("type", None)
            request_payload["labels"] = [payload["fallback_label"]]
            response = self.transport.rest(
                "POST", f"{self.repository_path}/issues", request_payload
            )
        else:
            if self.issue_type_mode == "native_or_label" and _type_dropped(
                response, payload["type"]
            ):
                ref = self._issue_ref(item_id, response)
                self.transport.rest(
                    "POST",
                    f"{self.repository_path}/issues/{ref.number}/labels",
                    {"labels": [payload["fallback_label"]]},
                )
                return ref
        return self._issue_ref(item_id, response)

    def update_issue(self, issue: GitHubIssueRef, payload: dict[str, Any]) -> None:
        request_payload = {
            key: value
            for key, value in payload.items()
            if key in {"title", "body", "state"}
        }
        desired_type = payload.get("type")
        desired_labels = payload.get("labels")
        if desired_type and self.issue_type_mode != "labels":
            request_payload["type"] = desired_type
        if desired_type and self.issue_type_mode == "labels":
            if isinstance(desired_labels, list):
                request_payload["labels"] = desired_labels
            else:
                if request_payload:
                    self.transport.rest(
                        "PATCH",
                        f"{self.repository_path}/issues/{issue.number}",
                        request_payload,
                    )
                self.transport.rest(
                    "POST",
                    f"{self.repository_path}/issues/{issue.number}/labels",
                    {"labels": [payload["fallback_label"]]},
                )
                return
        try:
            response = None
            if request_payload:
                response = self.transport.rest(
                    "PATCH",
                    f"{self.repository_path}/issues/{issue.number}",
                    request_payload,
                )
            if (
                desired_type
                and self.issue_type_mode == "native_or_label"
                and _type_dropped(response, desired_type)
            ):
                if isinstance(desired_labels, list):
                    self.transport.rest(
                        "PATCH",
                        f"{self.repository_path}/issues/{issue.number}",
                        {"labels": desired_labels},
                    )
                else:
                    self.transport.rest(
                        "POST",
                        f"{self.repository_path}/issues/{issue.number}/labels",
                        {"labels": [payload["fallback_label"]]},
                    )
        except GitHubApiError as exc:
            if (
                not desired_type
                or self.issue_type_mode != "native_or_label"
                or exc.status != 422
            ):
                raise
            request_payload.pop("type", None)
            if isinstance(desired_labels, list):
                request_payload["labels"] = desired_labels
                self.transport.rest(
                    "PATCH",
                    f"{self.repository_path}/issues/{issue.number}",
                    request_payload,
                )
            else:
                if request_payload:
                    self.transport.rest(
                        "PATCH",
                        f"{self.repository_path}/issues/{issue.number}",
                        request_payload,
                    )
                self.transport.rest(
                    "POST",
                    f"{self.repository_path}/issues/{issue.number}/labels",
                    {"labels": [payload["fallback_label"]]},
                )

    def adopt_issue(self, number: int, body: str) -> None:
        """Mark one existing issue as managed without changing anything else.

        Adoption writes the body and only the body: title, labels, type,
        assignees, comments and Project membership are left exactly as the
        repository already had them.
        """

        self.transport.rest(
            "PATCH",
            f"{self.repository_path}/issues/{int(number)}",
            {"body": body},
        )

    def close_issue(self, issue: GitHubIssueRef, state_reason: str) -> None:
        self.transport.rest(
            "PATCH",
            f"{self.repository_path}/issues/{issue.number}",
            {"state": "closed", "state_reason": state_reason},
        )

    def set_parent(self, child: GitHubIssueRef, parent: GitHubIssueRef) -> None:
        self.transport.rest(
            "POST",
            f"{self.repository_path}/issues/{parent.number}/sub_issues",
            {"sub_issue_id": child.database_id, "replace_parent": True},
        )

    def remove_parent(self, child: GitHubIssueRef, parent: GitHubIssueRef) -> None:
        self.transport.rest(
            "DELETE",
            f"{self.repository_path}/issues/{parent.number}/sub_issue",
            {"sub_issue_id": child.database_id},
        )

    def remove_dependency(
        self, issue: GitHubIssueRef, blocker: GitHubIssueRef
    ) -> None:
        self.transport.rest(
            "DELETE",
            f"{self.repository_path}/issues/{issue.number}"
            f"/dependencies/blocked_by/{blocker.database_id}",
        )

    def add_dependency(
        self, issue: GitHubIssueRef, blocker: GitHubIssueRef
    ) -> None:
        self.transport.rest(
            "POST",
            f"{self.repository_path}/issues/{issue.number}/dependencies/blocked_by",
            {"issue_id": blocker.database_id},
        )

    def create_label(self, payload: dict[str, Any]) -> None:
        self.transport.rest("POST", f"{self.repository_path}/labels", payload)

    def create_project_field(self, payload: dict[str, Any]) -> None:
        project_id, _ = self._load_project()
        input_payload: dict[str, Any] = {
            "projectId": project_id,
            "name": payload["name"],
            "dataType": payload["data_type"],
        }
        if payload["data_type"] == "SINGLE_SELECT":
            palette = ("GRAY", "BLUE", "YELLOW", "ORANGE", "GREEN", "PURPLE", "PINK", "RED")
            input_payload["singleSelectOptions"] = [
                {"name": option, "color": palette[index % len(palette)], "description": ""}
                for index, option in enumerate(payload["options"])
            ]
        elif payload["data_type"] == "ITERATION":
            # GitHub currently ignores an empty iterationConfiguration during
            # field creation.  Leave initialization to the separately
            # reviewed iteration-plan/iteration-apply flow after refresh.
            pass
        self.transport.graphql(
            """
            mutation CreateField($input: CreateProjectV2FieldInput!) {
              createProjectV2Field(input: $input) {
                projectV2Field {
                  ... on ProjectV2Field { id name dataType }
                  ... on ProjectV2SingleSelectField { id name dataType }
                  ... on ProjectV2IterationField { id name dataType }
                }
              }
            }
            """,
            {"input": input_payload},
        )
        self._project_fields = None

    def update_project_field_options(self, payload: dict[str, Any]) -> None:
        options = payload.get("options")
        if not isinstance(options, list) or not options:
            raise GitHubApiError(422, "Single-select field update requires options")
        self.transport.graphql(
            """
            mutation UpdateField($input: UpdateProjectV2FieldInput!) {
              updateProjectV2Field(input: $input) {
                projectV2Field {
                  ... on ProjectV2SingleSelectField { id name dataType }
                }
              }
            }
            """,
            {
                "input": {
                    "fieldId": payload["field_id"],
                    "singleSelectOptions": options,
                }
            },
        )
        self._project_fields = None

    def update_project_field_iterations(self, payload: dict[str, Any]) -> None:
        """Replace an iteration schedule with the complete reviewed configuration.

        GitHub deletes every iteration the mutation leaves out, and recreates one
        sent without its ID. Either way the items in it lose their sprint. So all
        existing iterations are sent, completed ones included, each with its ID.
        GitHub derives completion from the dates.
        """

        configuration = payload.get("iteration_configuration")
        if not isinstance(configuration, dict):
            raise GitHubApiError(422, "Iteration field update requires configuration")
        start_date = configuration.get("start_date")
        duration = configuration.get("duration_days")
        iterations = configuration.get("iterations")
        completed = configuration.get("completed_iterations") or []
        if (
            not isinstance(start_date, str)
            or isinstance(duration, bool)
            or not isinstance(duration, int)
            or duration < 1
            or not isinstance(iterations, list)
            or not iterations
            or not isinstance(completed, list)
        ):
            raise GitHubApiError(422, "Iteration field update configuration is incomplete")
        mutation_iterations = []
        entries = [(raw, True) for raw in completed] + [
            (raw, False) for raw in iterations
        ]
        for raw, is_completed in entries:
            if not isinstance(raw, dict):
                raise GitHubApiError(422, "Iteration field update entry is malformed")
            identifier = raw.get("id")
            title = raw.get("title")
            entry_start = raw.get("start_date")
            entry_duration = raw.get("duration_days")
            if (
                not isinstance(title, str)
                or not title
                or not isinstance(entry_start, str)
                or isinstance(entry_duration, bool)
                or not isinstance(entry_duration, int)
                or entry_duration < 1
                or raw.get("completed") is not is_completed
                or (identifier is None and is_completed)
                or (
                    identifier is not None
                    and (not isinstance(identifier, str) or not identifier)
                )
            ):
                raise GitHubApiError(422, "Iteration field update entry is incomplete")
            entry = {
                "title": title,
                "startDate": entry_start,
                "duration": entry_duration,
            }
            if identifier is not None:
                entry["id"] = identifier
            mutation_iterations.append(entry)
        mutation_iterations.sort(key=lambda entry: entry["startDate"])
        self.transport.graphql(
            """
            mutation UpdateIterationField($input: UpdateProjectV2FieldInput!) {
              updateProjectV2Field(input: $input) {
                projectV2Field {
                  ... on ProjectV2IterationField { id name dataType }
                }
              }
            }
            """,
            {
                "input": {
                    "fieldId": payload["field_id"],
                    "iterationConfiguration": {
                        "startDate": start_date,
                        "duration": duration,
                        "iterations": mutation_iterations,
                    },
                }
            },
        )
        self._project_fields = None

    def create_project_view(self, payload: dict[str, Any]) -> None:
        _, fields = self._load_project()
        request_payload: dict[str, Any] = {
            "name": payload["name"],
            "layout": payload["layout"],
            "filter": payload.get("filter", ""),
            "sort_by": [
                [
                    self._resolve_view_field(entry["field"], fields)["database_id"],
                    str(entry["direction"]).lower(),
                ]
                for entry in payload.get("sort_by", [])
            ],
            "group_by": [
                self._resolve_view_field(entry, fields)["database_id"]
                for entry in payload.get("group_by", [])
            ],
            "vertical_group_by": [
                self._resolve_view_field(entry, fields)["database_id"]
                for entry in payload.get("vertical_group_by", [])
            ],
        }
        if payload["layout"] != "roadmap":
            request_payload["visible_fields"] = [
                self._resolve_view_field(entry, fields)["database_id"]
                for entry in payload.get("visible_fields", [])
            ]
        self.transport.rest(
            "POST",
            f"{self._owner_views_path}/projectsV2/{self.project_number}/views",
            request_payload,
        )

    def update_project_view(self, payload: dict[str, Any]) -> None:
        _, fields = self._load_project()
        layout = str(payload["layout"]).lower()
        input_payload: dict[str, Any] = {
            "viewId": payload["view_id"],
            "name": payload["name"],
            "layout": f"{layout.upper()}_LAYOUT",
            "filter": payload.get("filter", ""),
        }
        if layout != "roadmap":
            input_payload["configuration"] = {
                "visibleFieldIds": [
                    self._resolve_view_field(entry, fields)["id"]
                    for entry in payload.get("visible_fields", [])
                ]
            }
        self.transport.graphql(
            """
            mutation UpdateView($input: UpdateProjectV2ViewInput!) {
              updateProjectV2View(input: $input) {
                projectV2View { id number name layout filter }
              }
            }
            """,
            {"input": input_payload},
        )

    @staticmethod
    def _resolve_view_field(
        reference: dict[str, Any], fields: dict[str, dict[str, Any]]
    ) -> dict[str, Any]:
        if not isinstance(reference, dict) or not isinstance(reference.get("name"), str):
            raise GitHubApiError(422, "Project view field reference is malformed")
        name = reference["name"]
        field = fields.get(name)
        if not field or not field.get("id"):
            raise GitHubApiError(422, f"Project field '{name}' has no GraphQL id")
        database_id = field.get("databaseId", field.get("fullDatabaseId"))
        try:
            database_id = int(database_id)
        except (TypeError, ValueError) as exc:
            raise GitHubApiError(
                422, f"Project field '{name}' has no REST database id"
            ) from exc
        expected_node_id = reference.get("id")
        expected_database_id = reference.get("database_id")
        if expected_node_id is not None and expected_node_id != field["id"]:
            raise GitHubApiError(
                409, f"Project field '{name}' GraphQL identity changed after review"
            )
        if expected_database_id is not None and int(expected_database_id) != database_id:
            raise GitHubApiError(
                409, f"Project field '{name}' REST identity changed after review"
            )
        return {"id": str(field["id"]), "database_id": database_id, "name": name}

    def add_project_item(self, issue: GitHubIssueRef, fields: dict[str, Any]) -> None:
        project_id, _ = self._load_project()
        data = self.transport.graphql(
            """
            mutation AddItem($project: ID!, $content: ID!) {
              addProjectV2ItemById(input: {projectId: $project, contentId: $content}) {
                item { id }
              }
            }
            """,
            {"project": project_id, "content": issue.node_id},
        )
        try:
            project_item_id = data["addProjectV2ItemById"]["item"]["id"]
        except (KeyError, TypeError) as exc:
            raise GitHubApiError(200, "Project add-item response omitted the item id") from exc
        self._project_items[issue.node_id] = project_item_id
        self._set_project_fields(project_item_id, fields)

    def set_project_fields(
        self, issue: GitHubIssueRef, fields: dict[str, Any]
    ) -> None:
        project_item_id = issue.project_item_id or self._project_items.get(issue.node_id)
        if not project_item_id:
            project_item_id = self._find_project_item(issue.node_id)
        self._set_project_fields(project_item_id, fields)

    def _load_project(self) -> tuple[str, dict[str, dict[str, Any]]]:
        if self._project_id and self._project_fields is not None:
            return self._project_id, self._project_fields
        data = self.transport.graphql(
            """
            query Project($owner: String!, $number: Int!) {
              owner: repositoryOwner(login: $owner) {
                __typename
                ... on ProjectV2Owner {
                projectV2(number: $number) {
                  id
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
                }
                }
              }
            }
            """,
            {"owner": self.owner, "number": self.project_number},
        )
        account = data.get("owner") or {}
        project = account.get("projectV2")
        if not project:
            raise GitHubApiError(
                404,
                f"Project {self.owner}#{self.project_number} was not found",
            )
        # The REST views API addresses both kinds of owner by login. GitHub's
        # docs call the user segment {user_id}, but a numeric ID returns 404
        # there (verified live on 2026-11-07); /users/{login} resolves.
        if account.get("__typename") == "User":
            self._owner_views_path = f"/users/{self.owner}"
        else:
            self._owner_views_path = f"/orgs/{self.owner}"
        self._project_id = str(project["id"])
        nodes = (project.get("fields") or {}).get("nodes") or []
        self._project_fields = {
            node["name"]: node
            for node in nodes
            if isinstance(node, dict) and node.get("name") and node.get("id")
        }
        return self._project_id, self._project_fields

    def _find_project_item(self, issue_node_id: str) -> str:
        project_id, _ = self._load_project()
        cursor: str | None = None
        while True:
            data = self.transport.graphql(
                """
                query ProjectItems($project: ID!, $cursor: String) {
                  node(id: $project) {
                    ... on ProjectV2 {
                      items(first: 100, after: $cursor) {
                        nodes {
                          id
                          content { ... on Issue { id } }
                        }
                        pageInfo { hasNextPage endCursor }
                      }
                    }
                  }
                }
                """,
                {"project": project_id, "cursor": cursor},
            )
            connection = ((data.get("node") or {}).get("items") or {})
            for node in connection.get("nodes") or []:
                content = node.get("content") or {}
                if content.get("id") == issue_node_id:
                    self._project_items[issue_node_id] = node["id"]
                    return node["id"]
            page_info = connection.get("pageInfo") or {}
            if not page_info.get("hasNextPage"):
                break
            cursor = page_info.get("endCursor")
        raise GitHubApiError(404, "Issue is not present in the configured Project")

    def _set_project_fields(
        self, project_item_id: str, fields: dict[str, Any]
    ) -> None:
        project_id, metadata = self._load_project()
        # Status goes last: a card that has one also has every other field, so
        # the next plan can tell a finished write from an interrupted one.
        for name in sorted(fields, key=lambda name: (name == "Status", name)):
            if name not in metadata:
                raise GitHubApiError(422, f"Project field '{name}' does not exist")
            field = metadata[name]
            data_type = field.get("dataType")
            raw_value = fields[name]
            if data_type == "NUMBER":
                value = {"number": float(raw_value)}
            elif data_type == "TEXT":
                value = {"text": str(raw_value)}
            elif data_type == "SINGLE_SELECT":
                option = next(
                    (
                        candidate
                        for candidate in field.get("options", [])
                        if candidate.get("name") == raw_value
                    ),
                    None,
                )
                if not option:
                    raise GitHubApiError(
                        422, f"Project field '{name}' has no option '{raw_value}'"
                    )
                value = {"singleSelectOptionId": option["id"]}
            elif data_type == "ITERATION":
                configuration = field.get("configuration") or {}
                if raw_value in {"@current", "@next"}:
                    raise GitHubApiError(
                        422,
                        f"Project iteration alias '{raw_value}' must be resolved by "
                        "a refreshed iteration plan before assignment",
                    )
                active = [
                    candidate
                    for candidate in configuration.get("iterations") or []
                    if candidate.get("title") == raw_value
                ]
                completed = [
                    candidate
                    for candidate in configuration.get("completedIterations") or []
                    if candidate.get("title") == raw_value
                ]
                if completed:
                    raise GitHubApiError(
                        422, f"Project iteration '{raw_value}' is completed"
                    )
                if len(active) > 1:
                    raise GitHubApiError(
                        422, f"Project iteration '{raw_value}' is ambiguous"
                    )
                iteration = active[0] if active else None
                if not iteration:
                    raise GitHubApiError(
                        422, f"Project field '{name}' has no iteration '{raw_value}'"
                    )
                value = {"iterationId": iteration["id"]}
            else:
                raise GitHubApiError(
                    422, f"Project field '{name}' has unsupported type '{data_type}'"
                )
            self.transport.graphql(
                """
                mutation SetField(
                  $project: ID!, $item: ID!, $field: ID!,
                  $value: ProjectV2FieldValue!
                ) {
                  updateProjectV2ItemFieldValue(input: {
                    projectId: $project, itemId: $item,
                    fieldId: $field, value: $value
                  }) { projectV2Item { id } }
                }
                """,
                {
                    "project": project_id,
                    "item": project_item_id,
                    "field": field["id"],
                    "value": value,
                },
            )


class GitHubPlanExecutor:
    """Resolve stable ABK ids and dispatch one already-reviewed sync action."""

    def __init__(
        self, service: Any, *, remote_snapshot: dict[str, Any]
    ) -> None:
        self.service = service
        self._issues: dict[str, GitHubIssueRef] = {}
        for raw in remote_snapshot.get("issues", []):
            item_id = raw.get("abk_id")
            if not item_id:
                continue
            try:
                self._issues[item_id] = GitHubIssueRef(
                    item_id=item_id,
                    number=int(raw["number"]),
                    database_id=int(raw["id"]),
                    node_id=str(raw["node_id"]),
                    url=str(raw.get("html_url") or raw.get("url") or ""),
                    project_item_id=raw.get("project_item_id"),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise ManifestError(
                    f"Remote issue '{item_id}' is missing GitHub identity fields"
                ) from exc

    def _get(self, item_id: str) -> GitHubIssueRef:
        try:
            return self._issues[item_id]
        except KeyError as exc:
            raise ManifestError(
                f"Sync action references unresolved GitHub issue '{item_id}'"
            ) from exc

    def __call__(self, action: SyncAction) -> None:
        if action.kind == "issue.create":
            self._issues[action.item_id] = self.service.create_issue(
                action.item_id, action.payload
            )
        elif action.kind == "issue.update":
            self.service.update_issue(self._get(action.item_id), action.payload)
        elif action.kind == "project.add_item":
            self.service.add_project_item(
                self._get(action.item_id), action.payload["fields"]
            )
        elif action.kind in {"project.set_fields", "project.transition"}:
            # A transition writes the same Project fields as any other update;
            # what makes it a transition is the reviewed, drift-bound plan that
            # authorized it, not a different mutation.
            self.service.set_project_fields(
                self._get(action.item_id), action.payload["fields"]
            )
        elif action.kind == "issue.set_parent":
            self.service.set_parent(
                self._get(action.item_id), self._get(action.payload["parent"])
            )
        elif action.kind == "issue.add_dependency":
            self.service.add_dependency(
                self._get(action.item_id), self._get(action.payload["depends_on"])
            )
        elif action.kind == "issue.close_parent":
            issue = self._get(action.item_id)
            self.service.close_issue(issue, action.payload["state_reason"])
            if action.payload.get("fields"):
                self.service.set_project_fields(issue, action.payload["fields"])
        elif action.kind == "issue.remove_parent":
            self.service.remove_parent(
                self._get(action.item_id), self._get(action.payload["parent"])
            )
        elif action.kind == "issue.remove_dependency":
            self.service.remove_dependency(
                self._get(action.item_id), self._get(action.payload["depends_on"])
            )
        else:
            raise ManifestError(f"Unsupported sync action kind '{action.kind}'")


class GitHubScaffoldExecutor:
    def __init__(self, service: GitHubService) -> None:
        self.service = service

    def __call__(self, action: ScaffoldAction) -> None:
        if action.kind == "project.field.create":
            self.service.create_project_field(action.payload)
        elif action.kind == "project.field.update_options":
            self.service.update_project_field_options(action.payload)
        elif action.kind == "project.field.update_iterations":
            current = action.precondition.get("field")
            configuration = action.payload.get("iteration_configuration") or {}
            if not isinstance(current, dict):
                raise ManifestError(
                    "Iteration update requires the reviewed field precondition"
                )
            if (
                (
                    current.get("id") is not None
                    and current.get("id") != action.payload.get("field_id")
                )
                or (
                    current.get("name") is not None
                    and current.get("name") != action.payload.get("name")
                )
            ):
                raise ManifestError(
                    "Iteration update does not bind the reviewed field identity"
                )
            current_configuration = current.get("iteration_configuration")
            if not isinstance(current_configuration, dict):
                raise ManifestError(
                    "Iteration update requires the reviewed field configuration"
                )
            previous = current_configuration.get("iterations") or []
            replacement = configuration.get("iterations") or []
            if replacement[: len(previous)] != previous:
                raise ManifestError(
                    "Iteration update does not preserve every observed active definition"
                )
            self.service.update_project_field_iterations(action.payload)
        elif action.kind == "repository.label.create":
            self.service.create_label(action.payload)
        elif action.kind == "project.view.create":
            self.service.create_project_view(action.payload)
        elif action.kind == "project.view.update":
            self.service.update_project_view(action.payload)
        else:
            raise ManifestError(f"Unsupported scaffold action kind '{action.kind}'")
