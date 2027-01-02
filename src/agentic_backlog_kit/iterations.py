from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Callable, Iterable

from .execution import ApplyReceipt, Journal, failure_hint, receipt, state_fingerprint
from .manifest import ManifestError, validate_manifest


_NUMBERED_TITLE = re.compile(r"^(?P<prefix>.*?)(?P<number>\d+)$")


class IterationAuthorizationError(PermissionError):
    pass


@dataclass(frozen=True, slots=True)
class IterationAction:
    kind: str
    payload: dict[str, Any]
    precondition: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "payload": self.payload,
            "precondition": self.precondition,
        }


@dataclass(frozen=True, slots=True)
class IterationPlan:
    target: str
    as_of: str
    resolved_title: str
    resolved_iteration_id: str | None
    actions: list[IterationAction]
    digest: str
    manifest_fingerprint: str
    snapshot_fingerprint: str

    @property
    def ready(self) -> bool:
        return not self.actions and self.resolved_iteration_id is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "as_of": self.as_of,
            "resolved_title": self.resolved_title,
            "resolved_iteration_id": self.resolved_iteration_id,
            "ready": self.ready,
            "digest": self.digest,
            "manifest_fingerprint": self.manifest_fingerprint,
            "snapshot_fingerprint": self.snapshot_fingerprint,
            "action_count": len(self.actions),
            "actions": [action.as_dict() for action in self.actions],
        }


def _parse_date(value: Any, label: str) -> date:
    if not isinstance(value, str):
        raise ManifestError(f"{label} must use YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ManifestError(
            f"{label} must be a real date written YYYY-MM-DD, not '{value}'"
        ) from exc


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ManifestError(f"{label} must be a positive integer")
    return value


def _entry(raw: Any, *, completed: bool, index: int) -> dict[str, Any]:
    label = "completed iteration" if completed else "active iteration"
    if not isinstance(raw, dict):
        raise ManifestError(f"Project {label} at index {index} must be an object")
    identifier = raw.get("id")
    title = raw.get("title")
    start = raw.get("start_date", raw.get("startDate"))
    duration = raw.get("duration_days", raw.get("duration"))
    if not isinstance(identifier, str) or not identifier:
        raise ManifestError(f"Project {label} '{title or index}' has no iteration id")
    if not isinstance(title, str) or not title.strip():
        raise ManifestError(f"Project {label} at index {index} has no title")
    start_value = _parse_date(start, f"Project iteration '{title}' start_date")
    duration_value = _positive_int(
        duration, f"Project iteration '{title}' duration_days"
    )
    return {
        "id": identifier,
        "title": title.strip(),
        "start_date": start_value.isoformat(),
        "duration_days": duration_value,
        "completed": completed,
    }


def _validate_entries(entries: Iterable[dict[str, Any]]) -> None:
    ordered = sorted(entries, key=lambda item: (item["start_date"], item["title"], item["id"]))
    ids: set[str] = set()
    titles: set[str] = set()
    previous: dict[str, Any] | None = None
    for item in ordered:
        if item["id"] in ids:
            raise ManifestError(f"Project iteration id '{item['id']}' is duplicated")
        if item["title"] in titles:
            raise ManifestError(
                f"Project iteration has duplicate title '{item['title']}'"
            )
        ids.add(item["id"])
        titles.add(item["title"])
        if previous is not None:
            previous_end = _parse_date(
                previous["start_date"], "Project iteration start_date"
            ) + timedelta(days=previous["duration_days"])
            current_start = _parse_date(item["start_date"], "Project iteration start_date")
            if current_start < previous_end:
                raise ManifestError(
                    f"Project iterations '{previous['title']}' and '{item['title']}' overlap"
                )
        previous = item


def normalize_iteration_field(raw_field: dict[str, Any]) -> dict[str, Any]:
    """Return the compact, canonical Project iteration field contract.

    GitHub exposes completed and non-completed entries separately and uses
    camelCase names. Local snapshots retain that distinction explicitly so a
    plan cannot silently target a completed iteration.
    """

    if not isinstance(raw_field, dict):
        raise ManifestError("Project iteration field must be an object")
    data_type = raw_field.get("data_type", raw_field.get("dataType"))
    if data_type != "ITERATION":
        raise ManifestError("Project iteration field must have type ITERATION")
    identifier = raw_field.get("id")
    name = raw_field.get("name")
    if not isinstance(identifier, str) or not identifier:
        raise ManifestError("Project iteration field has no GraphQL id")
    if not isinstance(name, str) or not name.strip():
        raise ManifestError("Project iteration field has no name")

    configuration = raw_field.get("iteration_configuration")
    if configuration is None:
        configuration = raw_field.get("configuration")
    if not isinstance(configuration, dict):
        raise ManifestError(f"Project iteration field '{name}' has no configuration")

    raw_duration = configuration.get("duration_days", configuration.get("duration"))
    raw_active = configuration.get("iterations", [])
    if raw_active is None:
        raw_active = []
    if not isinstance(raw_active, list):
        raise ManifestError(
            f"Project iteration field '{name}' iterations must be an array"
        )
    raw_completed = configuration.get(
        "completed_iterations", configuration.get("completedIterations", [])
    )
    if raw_completed is None:
        raw_completed = []
    if not isinstance(raw_completed, list):
        raise ManifestError(
            f"Project iteration field '{name}' completed iterations must be an array"
        )
    raw_start = configuration.get("start_date", configuration.get("startDate"))
    # GitHub's direct API can return duration 0 for a newly-created field
    # whose schedule is still uninitialized. Preserve that sentinel only when
    # there is no start and no active or completed server-owned entry.
    uninitialized = (
        isinstance(raw_duration, int)
        and not isinstance(raw_duration, bool)
        and raw_duration == 0
        and raw_start is None
        and not raw_active
        and not raw_completed
    )
    duration = (
        0
        if uninitialized
        else _positive_int(
            raw_duration, f"Project iteration field '{name}' duration_days"
        )
    )
    active = [
        _entry(item, completed=False, index=index)
        for index, item in enumerate(raw_active)
    ]
    completed = [
        _entry(item, completed=True, index=index)
        for index, item in enumerate(raw_completed)
    ]
    _validate_entries([*active, *completed])
    active.sort(key=lambda item: (item["start_date"], item["title"], item["id"]))
    completed.sort(key=lambda item: (item["start_date"], item["title"], item["id"]))

    start = raw_start
    known = [*active, *completed]
    if start is None and not known:
        # GitHub can create the field while ignoring an empty iteration
        # configuration.  Preserve that observed absence instead of deriving
        # a schedule from the local manifest or fabricating an iteration ID.
        start_value: str | None = None
    else:
        if start is None:
            start = min(item["start_date"] for item in known)
        start_value = _parse_date(
            start, f"Project iteration field '{name}' start_date"
        ).isoformat()
        if not known:
            raise ManifestError(
                f"Project iteration field '{name}' has a schedule start but no iterations"
            )

    database_id = raw_field.get("database_id")
    if database_id is None:
        database_id = raw_field.get("databaseId", raw_field.get("fullDatabaseId"))
    if database_id is not None:
        try:
            database_id = int(database_id)
        except (TypeError, ValueError) as exc:
            raise ManifestError(
                f"Project iteration field '{name}' has an invalid database id"
            ) from exc

    return {
        "id": identifier,
        "database_id": database_id,
        "name": name.strip(),
        "data_type": "ITERATION",
        "iteration_configuration": {
            "start_date": start_value,
            "duration_days": duration,
            "iterations": active,
            "completed_iterations": completed,
        },
    }


def discover_iterations(
    field: dict[str, Any], *, as_of: str | date | None = None
) -> dict[str, Any]:
    normalized = normalize_iteration_field(field)
    selected_date = date.today() if as_of is None else (
        as_of if isinstance(as_of, date) else _parse_date(as_of, "as_of")
    )
    configuration = normalized["iteration_configuration"]
    active = configuration["iterations"]
    current = [
        item
        for item in active
        if _parse_date(item["start_date"], "iteration start_date")
        <= selected_date
        < _parse_date(item["start_date"], "iteration start_date")
        + timedelta(days=item["duration_days"])
    ]
    if len(current) > 1:
        raise ManifestError(
            f"Project iteration field '{normalized['name']}' has ambiguous current iterations"
        )
    upcoming = [
        item
        for item in active
        if _parse_date(item["start_date"], "iteration start_date") > selected_date
    ]
    return {
        "field": normalized,
        "as_of": selected_date.isoformat(),
        "completed": list(configuration["completed_iterations"]),
        "current": current[0] if current else None,
        "upcoming": upcoming,
    }


def _iteration_config(manifest: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    data = validate_manifest(manifest)
    configuration = data["workflow"].get("iteration")
    if not isinstance(configuration, dict):
        raise ManifestError(
            "workflow.iteration must configure field, start_date, and duration_days"
        )
    return data, configuration


def _find_field(snapshot: dict[str, Any], name: str) -> dict[str, Any]:
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("fields"), list):
        raise ManifestError("Iteration planning requires a Project scaffold snapshot")
    matches = [
        field
        for field in snapshot["fields"]
        if isinstance(field, dict) and field.get("name") == name
    ]
    if len(matches) != 1:
        if not matches:
            raise ManifestError(f"Project iteration field '{name}' does not exist")
        raise ManifestError(f"Project iteration field '{name}' is ambiguous")
    return normalize_iteration_field(matches[0])


def _increment_title(title: str, amount: int = 1) -> str:
    match = _NUMBERED_TITLE.fullmatch(title)
    if not match:
        raise ManifestError(
            f"Cannot safely derive the next iteration title from '{title}'; "
            "use a numeric suffix"
        )
    raw_number = match.group("number")
    number = int(raw_number) + amount
    rendered = str(number).zfill(len(raw_number))
    return f"{match.group('prefix')}{rendered}"


def _new_entry(title: str, start: date, duration: int) -> dict[str, Any]:
    return {
        "id": None,
        "title": title,
        "start_date": start.isoformat(),
        "duration_days": duration,
        "completed": False,
    }


def _initialization_entries(
    *,
    field_name: str,
    start: date,
    duration: int,
    target: str,
    as_of: date,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Derive a first schedule only from explicit manifest and target inputs.

    An empty GitHub iteration field has no server-owned title or ID to use as
    an anchor.  Explicit titles therefore initialize exactly that title at the
    manifest's configured start.  Aliases use the deterministic ``<field> 1``
    sequence, but only while the manifest anchor can identify the requested
    current/next interval without inventing completed server state.
    """

    late = (
        f"The schedule in the manifest starts on {start.isoformat()}, and its first "
        f"{duration}-day sprint does not cover {as_of.isoformat()}. Set "
        "workflow.iteration.start_date to the day the first sprint starts, then plan again"
    )
    if target not in {"@current", "@next"}:
        # A first sprint already in the past would be created as completed, and
        # nothing could be assigned to it.
        if as_of >= start + timedelta(days=duration):
            raise ManifestError(late)
        entry = _new_entry(target, start, duration)
        return [entry], entry

    if as_of < start:
        if target == "@current":
            raise ManifestError(
                "Cannot initialize @current: the manifest's schedule starts on "
                f"{start.isoformat()}. Use @next, or an earlier workflow.iteration.start_date"
            )
        target_index = 0
    else:
        elapsed_days = (as_of - start).days
        interval_index = elapsed_days // duration
        if target == "@current":
            # Once the first interval has elapsed GitHub may classify its
            # definition as completed.  Without a server-owned schedule that
            # lifecycle state cannot be inferred safely during initialization.
            if interval_index > 0:
                raise ManifestError(late)
            target_index = 0
        else:
            target_index = interval_index + 1
            if target_index > 1:
                raise ManifestError(late)

    seed_title = f"{field_name} 1"
    entries = [
        _new_entry(
            _increment_title(seed_title, index),
            start + timedelta(days=duration * index),
            duration,
        )
        for index in range(target_index + 1)
    ]
    return entries, entries[target_index]


def _digest(
    *,
    target: str,
    as_of: str,
    resolved_title: str,
    resolved_iteration_id: str | None,
    actions: Iterable[IterationAction],
    manifest_fingerprint: str,
    snapshot_fingerprint: str,
) -> str:
    canonical = json.dumps(
        {
            "target": target,
            "as_of": as_of,
            "resolved_title": resolved_title,
            "resolved_iteration_id": resolved_iteration_id,
            "actions": [action.as_dict() for action in actions],
            "manifest_fingerprint": manifest_fingerprint,
            "snapshot_fingerprint": snapshot_fingerprint,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _iteration_plan(
    *,
    data: dict[str, Any],
    project_snapshot: dict[str, Any],
    target: str,
    as_of: date,
    resolved: dict[str, Any],
    actions: list[IterationAction],
) -> IterationPlan:
    manifest_fingerprint = state_fingerprint(data)
    snapshot_fingerprint = state_fingerprint(project_snapshot)
    as_of_value = as_of.isoformat()
    resolved_id = resolved.get("id")
    digest = _digest(
        target=target,
        as_of=as_of_value,
        resolved_title=resolved["title"],
        resolved_iteration_id=resolved_id,
        actions=actions,
        manifest_fingerprint=manifest_fingerprint,
        snapshot_fingerprint=snapshot_fingerprint,
    )
    return IterationPlan(
        target=target,
        as_of=as_of_value,
        resolved_title=resolved["title"],
        resolved_iteration_id=resolved_id,
        actions=actions,
        digest=digest,
        manifest_fingerprint=manifest_fingerprint,
        snapshot_fingerprint=snapshot_fingerprint,
    )


def build_iteration_plan(
    manifest: dict[str, Any],
    project_snapshot: dict[str, Any],
    *,
    target: str,
    as_of: str | date | None = None,
) -> IterationPlan:
    data, desired = _iteration_config(manifest)
    if not isinstance(target, str) or not target.strip():
        raise ManifestError("Iteration target must be a non-empty title, @current, or @next")
    target = target.strip()
    selected_date = date.today() if as_of is None else (
        as_of if isinstance(as_of, date) else _parse_date(as_of, "as_of")
    )
    field = _find_field(project_snapshot, desired["field"])
    lifecycle = discover_iterations(field, as_of=selected_date)
    configuration = field["iteration_configuration"]
    desired_duration = _positive_int(
        desired["duration_days"], "workflow.iteration.duration_days"
    )
    active = configuration["iterations"]
    completed = configuration["completed_iterations"]
    # Before the first sprint exists there is nothing a new length could move.
    if configuration["duration_days"] != desired_duration and (active or completed):
        raise ManifestError(
            f"Project iteration duration {configuration['duration_days']} does not match "
            f"manifest duration {desired_duration}; refusing an unsafe lifecycle update. "
            "Sprint length is fixed once the first sprint exists: set "
            f"workflow.iteration.duration_days back to {configuration['duration_days']}"
        )

    if not active and not completed:
        initialization_start = _parse_date(
            desired["start_date"], "workflow.iteration.start_date"
        )
        additions, resolved = _initialization_entries(
            field_name=field["name"],
            start=initialization_start,
            duration=desired_duration,
            target=target,
            as_of=selected_date,
        )
        replacement = {
            "start_date": initialization_start.isoformat(),
            "duration_days": desired_duration,
            "iterations": additions,
            "completed_iterations": [],
        }
        actions = [
            IterationAction(
                "project.field.update_iterations",
                {
                    "name": field["name"],
                    "field_id": field["id"],
                    "iteration_configuration": replacement,
                },
                {"field": field},
            )
        ]

        return _iteration_plan(
            data=data,
            project_snapshot=project_snapshot,
            target=target,
            as_of=selected_date,
            resolved=resolved,
            actions=actions,
        )

    completed_matches = [item for item in completed if item["title"] == target]
    if completed_matches:
        raise ManifestError(f"Iteration target '{target}' is completed")
    active_matches = [item for item in active if item["title"] == target]
    if target not in {"@current", "@next"} and active_matches:
        resolved = active_matches[0]
        actions: list[IterationAction] = []
    elif target == "@current" and lifecycle["current"] is not None:
        resolved = lifecycle["current"]
        actions = []
    elif target == "@next" and lifecycle["upcoming"]:
        resolved = lifecycle["upcoming"][0]
        actions = []
    else:
        known = sorted(
            [*active, *completed],
            key=lambda item: (item["start_date"], item["title"], item["id"]),
        )
        if not known:
            raise ManifestError(
                f"Project iteration field '{field['name']}' has no safe title/date anchor"
            )
        last = known[-1]
        last_start = _parse_date(last["start_date"], "iteration start_date")
        next_start = last_start + timedelta(days=last["duration_days"])
        current = lifecycle["current"]
        additions: list[dict[str, Any]] = []
        if current is None:
            if selected_date < next_start:
                raise ManifestError(
                    f"No sprint covers {selected_date.isoformat()}; the schedule is "
                    f"already planned to {next_start.isoformat()}. Use @next or an "
                    "exact sprint title"
                )
            # Planned a few days late, the next sprint in sequence still covers
            # today. Past that, a sprint would have to be skipped or invented.
            if selected_date >= next_start + timedelta(days=desired_duration):
                raise ManifestError(
                    f"The sprint schedule ended on {next_start.isoformat()}, and the "
                    f"next {desired_duration}-day sprint would not cover "
                    f"{selected_date.isoformat()}. Add a sprint that does in the "
                    f"Project's settings, under the '{field['name']}' field, then "
                    "refresh the snapshot"
                )
            derived_current = _new_entry(
                _increment_title(last["title"]), next_start, desired_duration
            )
            additions.append(derived_current)
            next_start += timedelta(days=desired_duration)
            last_title = derived_current["title"]
            derived_next = _new_entry(
                _increment_title(last_title), next_start, desired_duration
            )
            additions.append(derived_next)
            if target == "@current" or target == derived_current["title"]:
                resolved = derived_current
            else:
                resolved = derived_next
        else:
            derived_next = _new_entry(
                _increment_title(last["title"]), next_start, desired_duration
            )
            additions.append(derived_next)
            resolved = derived_next

        if target not in {"@current", "@next", resolved["title"]}:
            raise ManifestError(
                f"Iteration target '{target}' does not exist; the only safe derived "
                f"target is '{resolved['title']}'"
            )
        replacement = {
            "start_date": configuration["start_date"],
            "duration_days": configuration["duration_days"],
            "iterations": [*active, *additions],
            "completed_iterations": completed,
        }
        actions = [
            IterationAction(
                "project.field.update_iterations",
                {
                    "name": field["name"],
                    "field_id": field["id"],
                    "iteration_configuration": replacement,
                },
                {"field": field},
            )
        ]

    return _iteration_plan(
        data=data,
        project_snapshot=project_snapshot,
        target=target,
        as_of=selected_date,
        resolved=resolved,
        actions=actions,
    )


def apply_iteration_plan(
    plan: IterationPlan,
    *,
    executor: Callable[[IterationAction], Any],
    confirmation: str | None,
    manifest: dict[str, Any] | None = None,
    project_snapshot: dict[str, Any] | None = None,
    journal: Journal | None = None,
) -> ApplyReceipt:
    if not confirmation or confirmation != plan.digest:
        raise IterationAuthorizationError(
            "Iteration apply requires the exact reviewed plan digest"
        )
    if _digest(
        target=plan.target,
        as_of=plan.as_of,
        resolved_title=plan.resolved_title,
        resolved_iteration_id=plan.resolved_iteration_id,
        actions=plan.actions,
        manifest_fingerprint=plan.manifest_fingerprint,
        snapshot_fingerprint=plan.snapshot_fingerprint,
    ) != plan.digest:
        raise IterationAuthorizationError("Iteration plan changed after validation")
    if manifest is None or project_snapshot is None:
        raise IterationAuthorizationError(
            "Iteration apply requires a freshly verified manifest and Project snapshot"
        )
    fresh_plan = build_iteration_plan(
        manifest, project_snapshot, target=plan.target, as_of=plan.as_of
    )
    if fresh_plan.digest != plan.digest:
        raise IterationAuthorizationError(
            "Local or remote state drifted after review; rebuild and reconfirm the plan"
        )

    started_at = datetime.now(UTC).isoformat()
    completed: list[dict[str, Any]] = []
    current = receipt(
        plan.digest,
        plan.manifest_fingerprint,
        plan.snapshot_fingerprint,
        "running",
        len(plan.actions),
        completed,
        started_at,
    )
    if journal:
        journal(current)
    for action in plan.actions:
        try:
            executor(action)
        except Exception as exc:
            current = receipt(
                plan.digest,
                plan.manifest_fingerprint,
                plan.snapshot_fingerprint,
                "failed",
                len(plan.actions),
                completed,
                started_at,
                failed_action=action.as_dict(),
                error=f"{type(exc).__name__}: {exc}",
                hint=failure_hint(action.kind, action.payload, exc),
            )
            if journal:
                journal(current)
            raise
        completed.append(action.as_dict())
        current = receipt(
            plan.digest,
            plan.manifest_fingerprint,
            plan.snapshot_fingerprint,
            "running",
            len(plan.actions),
            completed,
            started_at,
        )
        if journal:
            journal(current)
    current = receipt(
        plan.digest,
        plan.manifest_fingerprint,
        plan.snapshot_fingerprint,
        "completed",
        len(plan.actions),
        completed,
        started_at,
    )
    if journal:
        journal(current)
    return current


def verify_iteration_apply(
    plan: IterationPlan,
    manifest: dict[str, Any],
    refreshed_snapshot: dict[str, Any],
) -> IterationPlan:
    """Verify convergence and server-owned identity preservation after apply."""

    verified = build_iteration_plan(
        manifest, refreshed_snapshot, target=plan.target, as_of=plan.as_of
    )
    if not verified.ready:
        raise IterationAuthorizationError(
            "Iteration update did not converge to an assignable target"
        )
    if plan.actions:
        previous_field = plan.actions[0].precondition.get("field")
        if not isinstance(previous_field, dict):
            raise IterationAuthorizationError(
                "Iteration update plan omitted the reviewed field precondition"
            )
        refreshed_field = _find_field(refreshed_snapshot, previous_field["name"])
        action_payload = plan.actions[0].payload
        if (
            action_payload.get("field_id") != previous_field.get("id")
            or action_payload.get("name") != previous_field.get("name")
        ):
            raise IterationAuthorizationError(
                "Iteration update plan changed its reviewed field identity"
            )
        if (
            refreshed_field["id"] != previous_field.get("id")
            or refreshed_field["database_id"] != previous_field.get("database_id")
        ):
            raise IterationAuthorizationError(
                "GitHub changed the reviewed iteration field identity during the configuration update"
            )
        expected_configuration = action_payload.get("iteration_configuration") or {}
        refreshed_configuration = refreshed_field["iteration_configuration"]
        if (
            refreshed_configuration["duration_days"]
            != expected_configuration.get("duration_days")
            or refreshed_configuration["start_date"]
            != expected_configuration.get("start_date")
        ):
            raise IterationAuthorizationError(
                "GitHub changed the reviewed iteration schedule identity during the configuration update"
            )
        for list_name in ("iterations", "completed_iterations"):
            previous_entries = previous_field["iteration_configuration"][list_name]
            refreshed_entries = refreshed_field["iteration_configuration"][list_name]
            refreshed_by_title = {entry["title"]: entry for entry in refreshed_entries}
            for entry in previous_entries:
                if refreshed_by_title.get(entry["title"]) != entry:
                    raise IterationAuthorizationError(
                        f"GitHub changed or removed reviewed iteration identity "
                        f"'{entry['title']}' during the configuration update"
                    )
        refreshed_active_by_title = {
            entry["title"]: entry
            for entry in refreshed_configuration["iterations"]
        }
        for expected in expected_configuration.get("iterations") or []:
            if expected.get("id") is not None:
                continue
            actual = refreshed_active_by_title.get(expected.get("title"))
            if (
                actual is None
                or not isinstance(actual.get("id"), str)
                or not actual["id"]
                or {
                    key: actual.get(key)
                    for key in ("title", "start_date", "duration_days", "completed")
                }
                != {
                    key: expected.get(key)
                    for key in ("title", "start_date", "duration_days", "completed")
                }
            ):
                raise IterationAuthorizationError(
                    f"GitHub did not preserve the planned iteration definition "
                    f"'{expected.get('title')}' or assign a server identity"
                )
    if not verified.resolved_iteration_id:
        raise IterationAuthorizationError(
            "Resolved iteration has no refreshed GitHub identity; do not assign items"
        )
    return verified


def iteration_plan_from_dict(data: dict[str, Any]) -> IterationPlan:
    if not isinstance(data, dict) or not isinstance(data.get("actions"), list):
        raise ManifestError("Iteration plan must contain an actions array")
    actions: list[IterationAction] = []
    for index, raw in enumerate(data["actions"]):
        if not isinstance(raw, dict):
            raise ManifestError(f"Iteration action at index {index} must be an object")
        kind = raw.get("kind")
        payload = raw.get("payload")
        precondition = raw.get("precondition")
        if not isinstance(kind, str) or not isinstance(payload, dict) or not isinstance(precondition, dict):
            raise ManifestError(f"Iteration action at index {index} is malformed")
        actions.append(IterationAction(kind, payload, precondition))
    required = (
        "target",
        "as_of",
        "resolved_title",
        "digest",
        "manifest_fingerprint",
        "snapshot_fingerprint",
    )
    if any(not isinstance(data.get(key), str) for key in required):
        raise ManifestError("Iteration plan metadata is malformed")
    resolved_id = data.get("resolved_iteration_id")
    if resolved_id is not None and not isinstance(resolved_id, str):
        raise ManifestError("Iteration plan resolved_iteration_id is malformed")
    digest = _digest(
        target=data["target"],
        as_of=data["as_of"],
        resolved_title=data["resolved_title"],
        resolved_iteration_id=resolved_id,
        actions=actions,
        manifest_fingerprint=data["manifest_fingerprint"],
        snapshot_fingerprint=data["snapshot_fingerprint"],
    )
    if digest != data["digest"]:
        raise ManifestError("Iteration plan digest does not match its actions")
    return IterationPlan(
        target=data["target"],
        as_of=data["as_of"],
        resolved_title=data["resolved_title"],
        resolved_iteration_id=resolved_id,
        actions=actions,
        digest=digest,
        manifest_fingerprint=data["manifest_fingerprint"],
        snapshot_fingerprint=data["snapshot_fingerprint"],
    )
