from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Callable, Iterable

from .execution import ApplyReceipt, Journal, failure_hint, receipt, state_fingerprint
from .manifest import ManifestError, canonical_guid, validate_manifest
from .priority import prioritize


class ApplyAuthorizationError(PermissionError):
    """Raised when apply is attempted without confirming the exact plan digest."""


@dataclass(frozen=True, slots=True)
class SyncAction:
    kind: str
    item_id: str
    payload: dict[str, Any]
    precondition: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "item_id": self.item_id,
            "payload": self.payload,
            "precondition": self.precondition,
        }


@dataclass(frozen=True, slots=True)
class SyncPlan:
    actions: list[SyncAction]
    digest: str
    manifest_fingerprint: str
    snapshot_fingerprint: str
    manage_body: bool = True
    transitions: dict[str, dict[str, Any]] = field(default_factory=dict)
    held_remote_edits: list[dict[str, Any]] = field(default_factory=list)
    overwrite_remote_edits: list[str] = field(default_factory=list)
    issue_closures: list[dict[str, Any]] = field(default_factory=list)
    # Links GitHub holds between two manifest items that the kit never
    # declared, so it leaves them alone.
    undeclared_links: list[dict[str, Any]] = field(default_factory=list)

    @property
    def priority_only(self) -> bool:
        return is_priority_only(self.actions)

    def as_dict(self) -> dict[str, Any]:
        return {
            "digest": self.digest,
            "manifest_fingerprint": self.manifest_fingerprint,
            "snapshot_fingerprint": self.snapshot_fingerprint,
            "manage_body": self.manage_body,
            "priority_only": self.priority_only,
            "transitions": self.transitions,
            "held_remote_edits": self.held_remote_edits,
            "overwrite_remote_edits": self.overwrite_remote_edits,
            "issue_closures": self.issue_closures,
            "undeclared_links": self.undeclared_links,
            "action_count": len(self.actions),
            "actions": [action.as_dict() for action in self.actions],
        }


PRIORITY_ONLY_AUTHORIZATION = "priority-only"
"""Receipt authorization for a plan applied under the Priority-only exemption."""

DIGEST_AUTHORIZATION = "digest"
"""Receipt authorization for a plan applied with its confirmed digest."""


def is_priority_only(actions: Iterable[SyncAction]) -> bool:
    """Return whether a plan consists solely of Priority field updates.

    Owner decision 2026-09-24 (S-R10-4): such a plan is pre-authorized, so it
    may be applied without a separate digest confirmation. The engine decides
    this from the actions themselves; nothing a plan file claims about itself
    is trusted. An empty plan is not Priority-only: there is nothing to
    authorize. Any other action kind, or a set_fields action that touches any
    field besides Priority, disqualifies the whole plan.
    """

    actions = list(actions)
    return bool(actions) and all(
        action.kind == "project.set_fields"
        and isinstance(action.payload.get("fields"), dict)
        and set(action.payload["fields"]) == {"Priority"}
        and set(action.payload) == {"fields"}
        for action in actions
    )


MARKER_PREFIX = "<!-- agentic-backlog-kit:"
MARKER_SUFFIX = "-->"


def render_marker(item: dict[str, Any]) -> str:
    """Render the hidden marker, carrying the canonical GUID only when present.

    The GUID is appended after `schema=1` rather than bumping the marker schema:
    every reader since 0.1.0 takes the id only up to the first `;`, so existing
    issue bodies stay valid and none has to be rewritten. An older kit that
    rewrites a body regenerates the marker without the key; that is the one
    loss, and it is documented rather than engineered around.
    """

    marker = f"id={item['id']};schema=1"
    if item.get("guid"):
        marker += f";guid={item['guid']}"
    return f"{MARKER_PREFIX}{marker} {MARKER_SUFFIX}"


def _marker_span(body: str | None) -> tuple[int, int] | None:
    if not body:
        return None
    start = body.find(MARKER_PREFIX + "id=")
    if start < 0:
        return None
    end = body.find(MARKER_SUFFIX, start)
    if end < 0:
        return None
    return start, end + len(MARKER_SUFFIX)


def extract_marker_fields(body: str | None) -> dict[str, str]:
    """Return the marker's `key=value` pairs, or an empty mapping without one."""

    span = _marker_span(body)
    if span is None:
        return {}
    inner = body[span[0] + len(MARKER_PREFIX) : span[1] - len(MARKER_SUFFIX)]
    fields: dict[str, str] = {}
    for part in inner.strip().split(";"):
        key, separator, value = part.partition("=")
        if separator and key.strip() and key.strip() not in fields:
            fields[key.strip()] = value.strip()
    return fields


def extract_guid(body: str | None) -> str | None:
    """Return the marker's GUID when it is canonical, otherwise None.

    A non-canonical value is treated as absent rather than trusted, so the next
    plan proposes correcting it instead of projecting a second identity.
    """

    return canonical_guid(extract_marker_fields(body).get("guid"))


def with_marker(body: str, item: dict[str, Any]) -> str:
    """Replace only the marker, preserving every other character of the body."""

    span = _marker_span(body)
    if span is None:
        return f"{render_marker(item)}\n\n{body}" if body.strip() else render_marker(item)
    return body[: span[0]] + render_marker(item) + body[span[1] :]


WRITTEN_PREFIX = "<!-- agentic-backlog-kit:written="
WRITTEN_SUFFIX = " -->"
WRITTEN_VERSION = "v1"
_HEX16 = frozenset("0123456789abcdef")


def _canonical_text(text: str) -> str:
    """Normalize line endings and trailing whitespace for a stable digest.

    GitHub may normalize CRLF to LF (or the reverse, depending on how a body
    was written), so the digest has to be computed over a form that does not
    change under that normalization alone.
    """

    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip()


def _strip_written_comment(body: str | None) -> str:
    """Return the body's content with the trailing written-comment removed.

    The comment is always the last line the kit writes, so anything after it
    is preserved untouched (there should be nothing) while the comment itself,
    and the newline that separates it from the content, is dropped.
    """

    text = _canonical_text(body or "")
    start = text.rfind(WRITTEN_PREFIX)
    if start < 0:
        return text
    end = text.find(WRITTEN_SUFFIX, start)
    if end < 0:
        return text
    content = text[:start]
    trailing = text[end + len(WRITTEN_SUFFIX) :].strip()
    if content.endswith("\n"):
        content = content[:-1]
    if trailing:
        # Unexpected trailing content after the comment; keep it rather than
        # silently discard it.
        content = f"{content}\n{trailing}" if content else trailing
    return content


def compute_title_digest(title: str) -> str:
    """Return the first 16 hex characters of sha256(canonical title)."""

    return hashlib.sha256(_canonical_text(title).encode("utf-8")).hexdigest()[:16]


def compute_body_digest(content: str) -> str:
    """Return the first 16 hex characters of sha256(canonical content).

    `content` is the body with the written-comment already removed.
    """

    return hashlib.sha256(_canonical_text(content).encode("utf-8")).hexdigest()[:16]


def render_written_comment(
    title_digest: str | None, body_digest: str | None
) -> str:
    """Render the baseline, recording only the fields the kit can vouch for.

    A field is omitted rather than guessed when no trustworthy digest exists
    for it - a preserved body the kit never wrote, for one - so a later reader
    sees that field as having no baseline instead of trusting prose nobody
    reviewed.
    """

    fields = [WRITTEN_VERSION]
    if title_digest is not None:
        fields.append(f"title={title_digest}")
    if body_digest is not None:
        fields.append(f"body={body_digest}")
    return f"{WRITTEN_PREFIX}{';'.join(fields)}{WRITTEN_SUFFIX}"


def with_written_comment(title: str, body: str) -> str:
    """Return `body` with a fresh written-comment baseline appended.

    Both the title and body digests are computed fresh from exactly the
    (title, content) pair being written. Used for a brand-new issue, where
    there is no prior baseline to carry forward for either field.
    """

    content = _strip_written_comment(body)
    comment = render_written_comment(
        compute_title_digest(title), compute_body_digest(content)
    )
    return f"{content}\n{comment}" if content else comment


def _is_hex16(value: str) -> bool:
    return len(value) == 16 and all(char in _HEX16 for char in value)


def extract_written_digests(body: str | None) -> tuple[str | None, str | None]:
    """Return the written-comment's (title_digest, body_digest).

    Each is `None` when the comment does not record it. Both come back `None`
    when the body carries no comment, an unknown version, or anything
    malformed: an unreadable baseline is treated exactly like an absent one,
    so the next plan installs a fresh, readable one rather than planning
    against a comment it cannot trust.
    """

    if not body:
        return None, None
    start = body.rfind(WRITTEN_PREFIX)
    if start < 0:
        return None, None
    start += len(WRITTEN_PREFIX)
    end = body.find(WRITTEN_SUFFIX, start)
    if end < 0:
        return None, None
    parts = body[start:end].strip().split(";")
    if not parts or parts[0] != WRITTEN_VERSION:
        return None, None
    fields: dict[str, str] = {}
    for part in parts[1:]:
        key, separator, value = part.partition("=")
        key, value = key.strip(), value.strip()
        if not separator or key not in {"title", "body"} or key in fields:
            return None, None
        if not _is_hex16(value):
            return None, None
        fields[key] = value
    if not fields:
        return None, None
    return fields.get("title"), fields.get("body")


def render_issue_body(item: dict[str, Any]) -> str:
    criteria = "\n".join(
        f"- [ ] {criterion}" for criterion in item["acceptance_criteria"]
    )
    # Text pasted from a managed issue can carry the kit's own comments. Left
    # as they are, they would be read back as this issue's markers.
    description, criteria = (
        text.replace(MARKER_PREFIX, "<!-- copied agentic-backlog-kit:")
        for text in (item["description"], criteria)
    )
    dependencies = ", ".join(item["depends_on"]) or "None"
    parent = item["parent"] or "None"
    return (
        f"{render_marker(item)}\n\n"
        f"## Outcome\n\n{description}\n\n"
        f"## Acceptance criteria\n\n{criteria or '- [ ] Define acceptance criteria'}\n\n"
        "## Backlog metadata\n\n"
        f"- Type: {item['type']}\n"
        f"- Parent: {parent}\n"
        f"- Depends on: {dependencies}\n"
    )


def declared_links(body: str | None) -> tuple[str | None, set[str]]:
    """The parent and dependencies the kit last wrote into an issue body.

    They are what separates a link the manifest dropped from one it never had:
    a person's own link, or one adoption could not express. A body without the
    kit's metadata declares nothing.
    """

    _, heading, metadata = (body or "").replace("\r\n", "\n").rpartition(
        "## Backlog metadata\n"
    )
    if not heading:
        return None, set()
    values = {"Parent": "", "Depends on": ""}
    for line in metadata.splitlines():
        name, separator, value = line.removeprefix("- ").partition(": ")
        if separator and name in values:
            values[name] = value.strip()
    parent = values["Parent"]
    return (
        parent if parent and parent != "None" else None,
        {
            dependency.strip()
            for dependency in values["Depends on"].split(",")
            if dependency.strip() and dependency.strip() != "None"
        },
    )


def parse_issue_body(body: str | None) -> dict[str, Any] | None:
    """Read an item's own text back out of a body `render_issue_body` wrote.

    Returns None for any other body: a person's text has no such parts, and
    guessing them would turn prose into acceptance criteria.
    """

    text = (body or "").replace("\r\n", "\n")
    _, opening, text = text.partition("## Outcome\n\n")
    content, heading, metadata = text.rpartition("\n\n## Backlog metadata\n")
    description, criteria_heading, listed = content.rpartition(
        "\n\n## Acceptance criteria\n\n"
    )
    if not (opening and heading and criteria_heading):
        return None
    criteria: list[str] = []
    for line in listed.split("\n"):
        if line.startswith(("- [ ] ", "- [x] ", "- [X] ")):
            criteria.append(line[6:])
        elif criteria:
            criteria[-1] += f"\n{line}"
    if criteria == ["Define acceptance criteria"]:
        criteria = []
    types = [
        line.removeprefix("- Type: ").strip()
        for line in metadata.splitlines()
        if line.startswith("- Type: ")
    ]
    return {
        "type": types[0] if types else None,
        "description": description,
        "acceptance_criteria": [entry for entry in criteria if entry.strip()],
    }


def first_body_rewrites(plan: SyncPlan) -> list[str]:
    """Items whose issue text this plan puts into the kit's template first.

    That is every issue someone else wrote and adoption only marked. The text is
    kept, but whoever approves the plan should know the issue will look different.
    """

    return [
        action.item_id
        for action in plan.actions
        if action.kind == "issue.update"
        and "## Backlog metadata" in str(action.payload.get("body") or "")
        and "## Backlog metadata"
        not in str((action.precondition.get("issue") or {}).get("body") or "")
    ]


# GitHub refuses anything longer, which would stop an apply partway through.
MAX_TITLE_LENGTH = 256
MAX_BODY_LENGTH = 65_536
_WRITTEN_COMMENT_ROOM = 100


def _require_githubs_limits(item: dict[str, Any], body: str) -> None:
    if len(item["title"]) > MAX_TITLE_LENGTH:
        raise ManifestError(
            f"Item '{item['id']}' has a title of {len(item['title'])} characters; "
            f"GitHub accepts at most {MAX_TITLE_LENGTH}"
        )
    if len(body) + _WRITTEN_COMMENT_ROOM > MAX_BODY_LENGTH:
        raise ManifestError(
            f"Item '{item['id']}' renders an issue body of {len(body)} characters; "
            f"GitHub accepts at most {MAX_BODY_LENGTH}, including the kit's own "
            "comments. Shorten its description or acceptance criteria"
        )


def extract_item_id(body: str | None) -> str | None:
    marker = "<!-- agentic-backlog-kit:id="
    if not body or marker not in body:
        return None
    value = body.split(marker, 1)[1].split(";", 1)[0].strip()
    return value or None


def _desired_fields(
    item: dict[str, Any], priority_score: float, *, sprint_field: str
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "Status": item["status"],
        "Impact": item["impact"],
        "Effort": item["effort"],
        "Business Value": item["business_value"],
        "Enabler Value": item["enabler_value"],
        "Priority": priority_score,
    }
    if item.get("sprint"):
        if item["sprint"] in {"@current", "@next"}:
            raise ManifestError(
                f"Item '{item['id']}' sprint alias must be resolved to an exact "
                "active iteration title before synchronization"
            )
        fields[sprint_field] = item["sprint"]
    return fields


def operational_field_names(sprint_field: str) -> tuple[str, ...]:
    """Return the Project fields GitHub owns for work it already tracks.

    Status and the iteration field describe what is happening to an item now.
    That is an observation about reality, and reality is reported by GitHub, so
    the manifest supplies these only when an item is first projected.
    """

    return ("Status", sprint_field)


def _split_operational(
    fields: dict[str, Any], sprint_field: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    operational_names = operational_field_names(sprint_field)
    planning = {
        name: value
        for name, value in fields.items()
        if name not in operational_names
    }
    operational = {
        name: value for name, value in fields.items() if name in operational_names
    }
    return planning, operational


def normalize_transitions(
    transitions: dict[str, dict[str, Any]] | None,
    data: dict[str, Any],
    remote_by_id: dict[str, dict[str, Any]],
    sprint_field: str,
) -> dict[str, dict[str, Any]]:
    """Validate requested operational transitions before anything is planned.

    A transition is the only way local intent may move Status or Sprint for work
    GitHub already tracks, so every request is checked against the manifest's
    vocabulary and against the item actually existing remotely.
    """

    if not transitions:
        return {}
    statuses = set(data["workflow"]["statuses"])
    local_ids = {item["id"] for item in data["items"]}
    normalized: dict[str, dict[str, Any]] = {}
    for item_id in sorted(transitions):
        requested = transitions[item_id]
        if not isinstance(requested, dict) or not requested:
            raise ManifestError(
                f"Transition for '{item_id}' must name at least one operational field"
            )
        if item_id not in local_ids:
            raise ManifestError(f"Transition references unknown item '{item_id}'")
        remote = remote_by_id.get(item_id)
        if remote is None:
            raise ManifestError(
                f"Transition for '{item_id}' requires an existing GitHub issue; "
                "synchronize the item before transitioning it"
            )
        if not remote.get("in_project", False):
            raise ManifestError(
                f"Transition for '{item_id}' requires the item to be in the Project; "
                "synchronize the item before transitioning it"
            )
        allowed = operational_field_names(sprint_field)
        for name, value in sorted(requested.items()):
            if name not in allowed:
                raise ManifestError(
                    f"Transition for '{item_id}' may only set {', '.join(allowed)}; "
                    f"got '{name}'"
                )
            if name == "Status" and value not in statuses:
                raise ManifestError(
                    f"Transition for '{item_id}' status '{value}' is not one of the "
                    "manifest workflow statuses"
                )
            if value in {"@current", "@next"}:
                raise ManifestError(
                    f"Transition for '{item_id}' sprint alias must be resolved to an "
                    "exact active iteration title"
                )
        normalized[item_id] = dict(sorted(requested.items()))
    return normalized


def _normalize_remote(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("issues", []), list):
        raise ManifestError("Remote snapshot must contain an issues array")
    remote_by_id: dict[str, dict[str, Any]] = {}
    for index, issue in enumerate(snapshot.get("issues", [])):
        if not isinstance(issue, dict):
            raise ManifestError(f"Remote issue at index {index} must be an object")
        item_id = issue.get("abk_id") or extract_item_id(issue.get("body"))
        if not item_id:
            continue
        if item_id in remote_by_id:
            raise ManifestError(
                f"Issues #{remote_by_id[item_id].get('number')} and "
                f"#{issue.get('number')} both carry the kit's marker for '{item_id}'. "
                "GitHub's \"Duplicate issue\" copies the marker with the body. Edit "
                "the copy's body on GitHub, delete its first line (the "
                f"'agentic-backlog-kit:id={item_id}' comment), and plan again"
            )
        remote_by_id[item_id] = issue
    return remote_by_id


def compose_operational_state(
    manifest: dict[str, Any], remote_snapshot: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return the manifest with fresh GitHub operational state applied.

    Planning asks what should happen next, which depends on what is happening
    now.  What is happening now is an observation, and GitHub reports it, so
    ranking and sprint selection read Status and the iteration field from a
    fresh snapshot rather than from local intent.

    A remote status the manifest does not define is reported but not adopted:
    scoring and sprint rules are expressed in the manifest's vocabulary, and
    silently importing a foreign status would give those rules a value they
    cannot reason about.  Scaffolding appends the manifest's statuses to the
    ones GitHub already offers, so a board can legitimately carry statuses the
    manifest has never heard of.

    Returns the composed manifest and the list of observed differences.
    """

    data = validate_manifest(manifest)
    remote_by_id = _normalize_remote(remote_snapshot)
    iteration = data["workflow"].get("iteration") or {}
    sprint_field = iteration.get("field", "Sprint")
    statuses = set(data["workflow"]["statuses"])

    composed = deepcopy(data)
    differences: list[dict[str, Any]] = []
    for item in composed["items"]:
        remote = remote_by_id.get(item["id"])
        if remote is None or not remote.get("in_project", False):
            continue
        fields = remote.get("project_fields") or {}

        observed_status = fields.get("Status")
        if isinstance(observed_status, str) and observed_status != item["status"]:
            if observed_status in statuses:
                differences.append(
                    {
                        "id": item["id"],
                        "field": "status",
                        "local": item["status"],
                        "remote": observed_status,
                        "applied": True,
                    }
                )
                item["status"] = observed_status
            else:
                differences.append(
                    {
                        "id": item["id"],
                        "field": "status",
                        "local": item["status"],
                        "remote": observed_status,
                        "applied": False,
                        "reason": "remote status is not a manifest workflow status",
                    }
                )

        # A card that has a Status has finished its first projection, so an
        # empty sprint there means nobody committed the item, or someone took
        # it out of the sprint. The manifest's sprint is then only old intent.
        observed_sprint = fields.get(sprint_field)
        cleared = not observed_sprint and isinstance(observed_status, str)
        if cleared:
            observed_sprint = None
        if (cleared or isinstance(observed_sprint, str)) and (
            observed_sprint != item["sprint"]
        ):
            differences.append(
                {
                    "id": item["id"],
                    "field": "sprint",
                    "local": item["sprint"],
                    "remote": observed_sprint,
                    "applied": True,
                }
            )
            item["sprint"] = observed_sprint

    return composed, differences


def _plan_digest(
    actions: Iterable[SyncAction],
    manifest_fingerprint: str,
    snapshot_fingerprint: str,
    manage_body: bool,
    transitions: dict[str, dict[str, Any]] | None = None,
    held_remote_edits: list[dict[str, Any]] | None = None,
    overwrite_remote_edits: list[str] | None = None,
    issue_closures: list[dict[str, Any]] | None = None,
    undeclared_links: list[dict[str, Any]] | None = None,
) -> str:
    payload = {
        "actions": [action.as_dict() for action in actions],
        "manifest_fingerprint": manifest_fingerprint,
        "snapshot_fingerprint": snapshot_fingerprint,
        "manage_body": manage_body,
        "transitions": transitions or {},
        "held_remote_edits": held_remote_edits or [],
        "overwrite_remote_edits": overwrite_remote_edits or [],
    }
    if issue_closures:
        # Added only when present, so a plan without one keeps its digest.
        payload["issue_closures"] = issue_closures
    if undeclared_links:
        payload["undeclared_links"] = undeclared_links
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _normalize_overwrite_remote_edits(
    overwrite_remote_edits: Iterable[str] | None,
    local_by_id: dict[str, dict[str, Any]],
) -> list[str]:
    """Reject unknown items up front; whether each is actually held is checked

    per item during planning, since that depends on the remote snapshot.
    """

    ids = sorted({str(item_id) for item_id in (overwrite_remote_edits or ())})
    unknown = [item_id for item_id in ids if item_id not in local_by_id]
    if unknown:
        raise ManifestError(
            "--overwrite-remote-edit references unknown item(s): "
            + ", ".join(unknown)
        )
    return ids


def _issue_title_body_plan(
    item: dict[str, Any],
    remote: dict[str, Any],
    desired_body: str,
    *,
    manage_body: bool,
    overwrite: bool,
) -> tuple[dict[str, Any], list[str], bool]:
    """Return the title/body change, the fields still held, and whether any was held.

    Title and body each carry their own written-comment digest, so an edit to
    one is detected independently of the other. A field is held when GitHub's
    current digest for it no longer matches the digest the kit's last write
    recorded *and* the field now differs from what the manifest wants; a field
    that is unheld is planned as usual.

    A held field that is being kept (not overwritten) is *not* silently
    rewritten into a fresh baseline: whenever the body is rewritten for the
    other field's sake (for example, a title-only update still has to refresh
    the comment), a kept field's own digest is carried forward unchanged from
    whatever the remote's existing comment recorded. That keeps a still-held
    field detectably held on the next plan rather than laundering the human's
    edit into a new baseline the moment the *other* field is legitimately
    rewritten.

    A preserved body (`manage_body=False`) never holds its content - the kit
    only ever touches the identity marker there, never arbitrary prose - but
    its title is held on exactly the same terms as a managed body's.

    `overwrite` disables holding for this item: a held field is planned with
    the manifest's value regardless, which also lets its digest refresh.
    """

    remote_title = remote.get("title") or ""
    remote_body = remote.get("body")
    remote_content = _strip_written_comment(remote_body)
    old_title_digest, old_body_digest = extract_written_digests(remote_body)
    current_title_digest = compute_title_digest(remote_title)
    current_body_digest = compute_body_digest(remote_content)

    title_differs = remote_title != item["title"]
    title_held = (
        old_title_digest is not None
        and old_title_digest != current_title_digest
        and title_differs
    )

    if manage_body:
        candidate_content = _canonical_text(desired_body)
        body_differs = remote_content != candidate_content
        # A comment that vouches for the title but not the body was written
        # while the body was preserved: that prose is a person's, never the
        # kit's, so switching to a managed body must not overwrite it unasked.
        body_unvouched = old_title_digest is not None and old_body_digest is None
        body_held = body_differs and (
            body_unvouched
            or (old_body_digest is not None and old_body_digest != current_body_digest)
        )
    else:
        # A preserved body still carries the kit's marker, so the GUID is
        # corrected in place without touching anything else in it. Its prose is
        # never held, because the kit does not manage it.
        guid_mismatch = extract_guid(remote_body) != item.get("guid")
        candidate_content = (
            _canonical_text(with_marker(remote_content, item))
            if guid_mismatch
            else remote_content
        )
        body_held = False

    was_any_field_held = title_held or body_held
    keep_title = title_held and not overwrite
    keep_body = body_held and not overwrite

    final_title = remote_title if keep_title else item["title"]
    final_content = remote_content if keep_body else candidate_content

    # The digest each field is left with. A kept (held) field carries its
    # recorded digest forward, so it stays held after the other field is
    # rewritten. Any other field now holds exactly what the manifest wants, so
    # its current value is the trusted baseline: that covers a fresh write, an
    # issue created before baselines existed, and a GitHub edit the manifest
    # has since accepted - which would otherwise keep a stale digest and hold
    # the owner's next legitimate change as if a person had made it.
    title_digest = (
        old_title_digest if keep_title else compute_title_digest(final_title)
    )
    if not manage_body:
        # A preserved body's prose was never reviewed against any manifest,
        # so it is never promoted to a trusted baseline. Otherwise a later
        # switch to a managed body would overwrite that prose with no hold.
        body_digest = old_body_digest
    elif keep_body:
        body_digest = old_body_digest
    else:
        body_digest = compute_body_digest(final_content)

    title_changing = final_title != remote_title
    content_changing = final_content != remote_content
    baseline_changing = (title_digest, body_digest) != (
        old_title_digest,
        old_body_digest,
    )

    issue_changes: dict[str, Any] = {}
    if title_changing:
        issue_changes["title"] = final_title
    if title_changing or content_changing or baseline_changing:
        comment = render_written_comment(title_digest, body_digest)
        new_body = f"{final_content}\n{comment}" if final_content else comment
        if new_body != _canonical_text(remote_body or ""):
            issue_changes["body"] = new_body

    held_fields = (["title"] if keep_title else []) + (["body"] if keep_body else [])
    return issue_changes, held_fields, was_any_field_held


def _completed_parents(
    data: dict[str, Any],
    local_by_id: dict[str, dict[str, Any]],
    remote_by_id: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return open parents whose every child is closed on GitHub (S-R10-2).

    Children are the manifest items naming the parent, and those GitHub places
    under it while the manifest gives them no parent. A parent with no
    children, a child not yet on GitHub, or any open child is never proposed:
    closing is supported only by the evidence of every child's closure. Maps
    each proposed parent to the observed state of its children, which the
    plan records as the action's remote precondition.
    """

    children: dict[str, list[str]] = {}
    for item in data["items"]:
        if item["parent"]:
            children.setdefault(item["parent"], []).append(item["id"])
        else:
            observed_parent = remote_by_id.get(item["id"], {}).get("parent_abk_id")
            if observed_parent in local_by_id:
                children.setdefault(observed_parent, []).append(item["id"])
    proposed: dict[str, dict[str, Any]] = {}
    for parent_id in sorted(children):
        parent_remote = remote_by_id.get(parent_id)
        if parent_id not in local_by_id or parent_remote is None:
            continue
        if parent_remote.get("state") != "open":
            continue
        observed: dict[str, Any] = {}
        for child_id in sorted(children[parent_id]):
            child_remote = remote_by_id.get(child_id)
            if child_remote is None or child_remote.get("state") != "closed":
                break
            observed[child_id] = {
                "number": child_remote.get("number"),
                "state": "closed",
            }
        else:
            proposed[parent_id] = observed
    return proposed


AUTO_CLOSE_WORKFLOW = "Auto-close issue"
"""GitHub's name for the built-in Project workflow that closes an issue."""

# The other names GitHub gives built-in workflows. None of them closes an issue.
_HARMLESS_WORKFLOWS = frozenset(
    {
        "Auto-add sub-issues to project",
        "Auto-add to project",
        "Auto-archive items",
        "Code changes requested",
        "Code review approved",
        "Item added to project",
        "Item closed",
        "Item reopened",
        "Pull request linked to issue",
        "Pull request merged",
    }
)


def _auto_close(remote_snapshot: dict[str, Any]) -> tuple[str, str] | None:
    """Say whether the Project closes an issue that reaches a done Status.

    GitHub exposes only a workflow's name and whether it is on, not the Status
    that triggers it. So "expected" is the strongest claim available, and a
    workflow under an unknown name might be the closing one, renamed.
    """

    workflows = remote_snapshot.get("project_workflows")
    if not isinstance(workflows, list):
        return (
            "possible",
            "the Project's workflows could not be read, and GitHub offers one "
            "that closes an issue when its Status becomes done",
        )
    enabled = {entry.get("name") for entry in workflows if entry.get("enabled")}
    if AUTO_CLOSE_WORKFLOW in enabled:
        return (
            "expected",
            f"the Project's {AUTO_CLOSE_WORKFLOW!r} workflow is on",
        )
    if any(entry.get("name") == AUTO_CLOSE_WORKFLOW for entry in workflows):
        return None
    unknown = sorted(str(name) for name in enabled - _HARMLESS_WORKFLOWS)
    if unknown:
        return (
            "possible",
            "the Project has workflows the kit does not recognize, and one may "
            f"close issues: {', '.join(unknown)}",
        )
    return None


def _issue_closures(
    actions: Iterable[SyncAction],
    remote_by_id: dict[str, dict[str, Any]],
    done_statuses: Iterable[str],
    remote_snapshot: dict[str, Any],
) -> list[dict[str, Any]]:
    """List open issues GitHub will or may close because of this plan's writes.

    The kit does not close these; the Project does, once an action moves the
    issue to a done Status. `issue.close_parent` is absent because it is itself
    a planned closure.
    """

    auto_close = _auto_close(remote_snapshot)
    if auto_close is None:
        return []
    likelihood, reason = auto_close
    done = set(done_statuses)
    closures = []
    for action in actions:
        if action.kind not in {
            "project.add_item",
            "project.set_fields",
            "project.transition",
        }:
            continue
        status = action.payload["fields"].get("Status")
        remote = remote_by_id.get(action.item_id)
        if status not in done or (remote and remote.get("state") == "closed"):
            continue
        closures.append(
            {
                "item_id": action.item_id,
                "issue_number": remote.get("number") if remote else None,
                "status": status,
                "closes": likelihood,
                "reason": reason,
            }
        )
    return closures


def _issue_number(
    remote_by_id: dict[str, dict[str, Any]], item_id: str
) -> int | None:
    remote = remote_by_id.get(item_id)
    return remote.get("number") if remote else None


def build_sync_plan(
    manifest: dict[str, Any],
    remote_snapshot: dict[str, Any],
    *,
    manage_body: bool = True,
    transitions: dict[str, dict[str, Any]] | None = None,
    overwrite_remote_edits: Iterable[str] | None = None,
) -> SyncPlan:
    """Build an idempotent local-to-GitHub plan without performing mutations.

    Ordinary synchronization never rewrites Status or the iteration field for
    work GitHub already tracks: those describe what is happening now, and
    GitHub observes that.  An item still receives the manifest's operational
    defaults the first time it is projected, and an explicit reviewed
    transition is the one way local intent may move them afterwards.

    A managed title or body is held back rather than planned when GitHub
    reports it changed since the kit's own last write: an agent confirming an
    ordinary plan must not be able to silently revert a human's edit.
    `overwrite_remote_edits` names items whose held edit the caller has
    reviewed and wants to overwrite with the manifest's version anyway; each
    must actually be held, or the request is rejected before anything is
    planned.
    """

    data = validate_manifest(manifest)
    remote_by_id = _normalize_remote(remote_snapshot)
    local_by_id = {item["id"]: item for item in data["items"]}
    iteration = data["workflow"].get("iteration") or {}
    sprint_field = iteration.get("field", "Sprint")
    requested_transitions = normalize_transitions(
        transitions, data, remote_by_id, sprint_field
    )
    normalized_overwrites = _normalize_overwrite_remote_edits(
        overwrite_remote_edits, local_by_id
    )
    overwrite_ids = set(normalized_overwrites)

    # Priority is a planning field derived from operational state, so it is
    # computed from fresh GitHub state with this plan's own transitions already
    # applied.  A plan should describe the state it intends to leave behind; if
    # it scored the state it found, every transition would need a second sync to
    # settle the priorities it just invalidated.
    operational, _ = compose_operational_state(manifest, remote_snapshot)
    intended = {item["id"]: item for item in operational["items"]}
    done_status = data["workflow"]["done_statuses"][0]
    completed_parents = _completed_parents(data, local_by_id, remote_by_id)
    for item_id, fields in requested_transitions.items():
        target = intended.get(item_id)
        if target is None:  # pragma: no cover - rejected during normalization
            continue
        if "Status" in fields:
            target["status"] = fields["Status"]
        if sprint_field in fields:
            target["sprint"] = fields[sprint_field]
    # A proposed closure leaves its parent Done, so it is scored that way for
    # the same reason a transition is.
    for parent_id in completed_parents:
        intended[parent_id]["status"] = done_status
    score_by_id = {entry.id: entry.priority_score for entry in prioritize(operational)}

    creates: list[SyncAction] = []
    updates: list[SyncAction] = []
    project_actions: list[SyncAction] = []
    transition_actions: list[SyncAction] = []
    relationship_actions: list[SyncAction] = []
    removal_actions: list[SyncAction] = []
    undeclared_links: list[dict[str, Any]] = []
    held_remote_edits: list[dict[str, Any]] = []

    for item_id in sorted(local_by_id):
        item = local_by_id[item_id]
        remote = remote_by_id.get(item_id)
        desired_body = render_issue_body(item)
        if manage_body or remote is None:
            _require_githubs_limits(item, desired_body)
        desired_fields = _desired_fields(
            item, score_by_id[item_id], sprint_field=sprint_field
        )
        force_overwrite = item_id in overwrite_ids

        if remote is None:
            if force_overwrite:
                raise ManifestError(
                    f"--overwrite-remote-edit item '{item_id}' is not held for a "
                    "remote edit; it does not exist on GitHub yet"
                )
            creates.append(
                SyncAction(
                    "issue.create",
                    item_id,
                    {
                        "title": item["title"],
                        "body": with_written_comment(item["title"], desired_body),
                        "type": item["type"],
                        "fallback_label": f"type:{item['type'].lower()}",
                    },
                    {"issue": None},
                )
            )
            project_actions.append(
                SyncAction(
                    "project.add_item",
                    item_id,
                    {"fields": desired_fields},
                    {"issue": None, "requires": "issue.create"},
                )
            )
        else:
            issue_changes, held_fields, was_any_field_held = _issue_title_body_plan(
                item,
                remote,
                desired_body,
                manage_body=manage_body,
                overwrite=force_overwrite,
            )
            if force_overwrite and not was_any_field_held:
                raise ManifestError(
                    f"--overwrite-remote-edit item '{item_id}' is not held for a "
                    "remote edit"
                )
            if held_fields:
                held_remote_edits.append(
                    {
                        "item_id": item_id,
                        "issue_number": remote.get("number"),
                        "fields": held_fields,
                        "reason": "edited on GitHub since the kit last wrote it",
                        "hint": (
                            "Update the manifest item to accept the GitHub edit, "
                            f"or pass --overwrite-remote-edit {item_id} to restore "
                            "the manifest's version"
                        ),
                    }
                )
            if remote.get("type") != item["type"]:
                issue_changes["type"] = item["type"]
                fallback_label = f"type:{item['type'].lower()}"
                issue_changes["fallback_label"] = fallback_label
                if isinstance(remote.get("labels"), list):
                    unmanaged_labels = sorted(
                        {
                            label
                            for label in remote["labels"]
                            if isinstance(label, str)
                            and not label.casefold().startswith("type:")
                        }
                    )
                    issue_changes["labels"] = unmanaged_labels + [fallback_label]
            if issue_changes:
                updates.append(
                    SyncAction("issue.update", item_id, issue_changes, {"issue": remote})
                )

            if not remote.get("in_project", False):
                project_actions.append(
                    SyncAction(
                        "project.add_item",
                        item_id,
                        {"fields": desired_fields},
                        {"issue": remote},
                    )
                )
            else:
                current_fields = remote.get("project_fields") or {}
                planning_fields, operational_fields = _split_operational(
                    desired_fields, sprint_field
                )
                requested = requested_transitions.get(item_id)
                if (
                    not current_fields.get("Status")
                    and item_id not in completed_parents
                    and (
                        remote.get("state") != "closed"
                        or item["status"] in data["workflow"]["done_statuses"]
                    )
                ):
                    # No Status means nothing has been observed yet: the add was
                    # interrupted, or something else added the card. The first
                    # projection is finished here, or the card would stay in "No
                    # Status" while every later sync called it converged.
                    planning_fields.update(
                        {
                            name: value
                            for name, value in operational_fields.items()
                            if not current_fields.get(name)
                            and name not in (requested or {})
                        }
                    )
                changed_fields = {
                    name: value
                    for name, value in planning_fields.items()
                    if current_fields.get(name) != value
                }
                if changed_fields:
                    project_actions.append(
                        SyncAction(
                            "project.set_fields",
                            item_id,
                            {"fields": changed_fields},
                            {"issue": remote},
                        )
                    )

                if requested:
                    changed_operational = {
                        name: value
                        for name, value in requested.items()
                        if current_fields.get(name) != value
                    }
                    if changed_operational:
                        transition_actions.append(
                            SyncAction(
                                "project.transition",
                                item_id,
                                {"fields": changed_operational},
                                {
                                    "issue": remote,
                                    "observed": {
                                        name: current_fields.get(name)
                                        for name in sorted(changed_operational)
                                    },
                                },
                            )
                        )

        current_parent = remote.get("parent_abk_id") if remote else None
        # S-R10-3: a link the manifest no longer declares is removed, but only
        # when both ends are manifest items and the kit declared it before. A
        # link to anything else, managed elsewhere or not managed at all, is
        # never touched, and one the kit never declared is kept and reported. A
        # changed parent needs no removal: set_parent replaces it.
        declared_parent, declared_dependencies = declared_links(
            remote.get("body") if remote else None
        )
        if (
            remote is not None
            and current_parent in local_by_id
            and item["parent"] is None
            and current_parent != declared_parent
            # GitHub cannot hold the reverse of a link it is about to get.
            and local_by_id[current_parent]["parent"] != item_id
        ):
            undeclared_links.append({"item_id": item_id, "parent": current_parent})
        elif (
            remote is not None
            and current_parent in local_by_id
            and item["parent"] is None
        ):
            removal_actions.append(
                SyncAction(
                    "issue.remove_parent",
                    item_id,
                    {
                        "parent": current_parent,
                        "restore": {
                            "kind": "issue.set_parent",
                            "item_id": item_id,
                            "payload": {"parent": current_parent},
                            "issue_number": remote.get("number"),
                            "parent_issue_number": _issue_number(
                                remote_by_id, current_parent
                            ),
                        },
                    },
                    {"issue": remote},
                )
            )
        if item["parent"] and current_parent != item["parent"]:
            relationship_actions.append(
                SyncAction(
                    "issue.set_parent",
                    item_id,
                    {"parent": item["parent"]},
                    {"issue": remote},
                )
            )

        current_dependencies = set(
            remote.get("depends_on_abk_ids", []) if remote else []
        )
        for dependency in sorted(current_dependencies - set(item["depends_on"])):
            if remote is None or dependency not in local_by_id:
                continue
            if (
                dependency not in declared_dependencies
                and item_id not in local_by_id[dependency]["depends_on"]
            ):
                undeclared_links.append(
                    {"item_id": item_id, "depends_on": dependency}
                )
                continue
            removal_actions.append(
                SyncAction(
                    "issue.remove_dependency",
                    item_id,
                    {
                        "depends_on": dependency,
                        "restore": {
                            "kind": "issue.add_dependency",
                            "item_id": item_id,
                            "payload": {"depends_on": dependency},
                            "issue_number": remote.get("number"),
                            "blocker_issue_number": _issue_number(
                                remote_by_id, dependency
                            ),
                        },
                    },
                    {"issue": remote},
                )
            )
        for dependency in sorted(set(item["depends_on"]) - current_dependencies):
            relationship_actions.append(
                SyncAction(
                    "issue.add_dependency",
                    item_id,
                    {"depends_on": dependency},
                    {"issue": remote},
                )
            )

    closure_actions: list[SyncAction] = []
    for parent_id, children in completed_parents.items():
        remote = remote_by_id[parent_id]
        payload: dict[str, Any] = {"state": "closed", "state_reason": "completed"}
        current_status = (remote.get("project_fields") or {}).get("Status")
        if remote.get("in_project", False) and current_status != done_status:
            payload["fields"] = {"Status": done_status}
        closure_actions.append(
            SyncAction(
                "issue.close_parent",
                parent_id,
                payload,
                {"issue": remote, "children": children},
            )
        )

    actions = (
        creates
        # Removals precede updates because the body records which links the kit
        # declared: an apply that stopped in between would forget them. They
        # precede additions so that reversing a dependency never asks GitHub to
        # hold both directions, which it refuses as a cycle.
        + removal_actions
        + updates
        + project_actions
        + transition_actions
        + relationship_actions
        + closure_actions
    )
    issue_closures = _issue_closures(
        actions, remote_by_id, data["workflow"]["done_statuses"], remote_snapshot
    )
    held_remote_edits.sort(key=lambda entry: entry["item_id"])
    manifest_fingerprint = state_fingerprint(data)
    snapshot_fingerprint = state_fingerprint(remote_snapshot)
    return SyncPlan(
        actions=actions,
        digest=_plan_digest(
            actions,
            manifest_fingerprint,
            snapshot_fingerprint,
            manage_body,
            requested_transitions,
            held_remote_edits,
            normalized_overwrites,
            issue_closures,
            undeclared_links,
        ),
        manifest_fingerprint=manifest_fingerprint,
        snapshot_fingerprint=snapshot_fingerprint,
        manage_body=manage_body,
        transitions=requested_transitions,
        held_remote_edits=held_remote_edits,
        overwrite_remote_edits=normalized_overwrites,
        issue_closures=issue_closures,
        undeclared_links=undeclared_links,
    )


def apply_plan(
    plan: SyncPlan,
    *,
    executor: Callable[[SyncAction], Any],
    confirmation: str | None,
    manifest: dict[str, Any] | None = None,
    remote_snapshot: dict[str, Any] | None = None,
    journal: Journal | None = None,
) -> ApplyReceipt:
    """Execute only the exact plan the caller reviewed and confirmed.

    A plan made solely of Priority field updates is pre-authorized (S-R10-4)
    and may be applied with no confirmation. It is still rebuilt against fresh
    state below and must match exactly, so the exemption cannot carry any
    other change. A confirmation that is given must match the digest, even
    for a Priority-only plan.
    """

    if confirmation is None and plan.priority_only:
        authorization = PRIORITY_ONLY_AUTHORIZATION
    elif confirmation and confirmation == plan.digest:
        authorization = DIGEST_AUTHORIZATION
    elif confirmation is None:
        raise ApplyAuthorizationError(
            "Apply requires the exact digest of the reviewed sync plan; only a "
            "plan made solely of Priority field updates is pre-authorized"
        )
    else:
        raise ApplyAuthorizationError(
            "Apply requires the exact digest of the reviewed sync plan"
        )
    if _plan_digest(
        plan.actions,
        plan.manifest_fingerprint,
        plan.snapshot_fingerprint,
        plan.manage_body,
        plan.transitions,
        plan.held_remote_edits,
        plan.overwrite_remote_edits,
        plan.issue_closures,
        plan.undeclared_links,
    ) != plan.digest:
        raise ApplyAuthorizationError("Sync plan changed after validation")
    if manifest is None or remote_snapshot is None:
        raise ApplyAuthorizationError(
            "Apply requires a freshly verified manifest and remote snapshot"
        )
    fresh_plan = build_sync_plan(
        manifest,
        remote_snapshot,
        manage_body=plan.manage_body,
        transitions=plan.transitions,
        overwrite_remote_edits=plan.overwrite_remote_edits,
    )
    if fresh_plan.digest != plan.digest:
        raise ApplyAuthorizationError(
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
        authorization=authorization,
        issue_closures=plan.issue_closures,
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
                authorization=authorization,
                issue_closures=plan.issue_closures,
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
            authorization=authorization,
            issue_closures=plan.issue_closures,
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
        authorization=authorization,
        issue_closures=plan.issue_closures,
    )
    if journal:
        journal(current)
    return current


def sync_plan_from_dict(data: dict[str, Any]) -> SyncPlan:
    if not isinstance(data, dict) or not isinstance(data.get("actions"), list):
        raise ManifestError("Sync plan must contain an actions array")
    actions: list[SyncAction] = []
    for index, raw in enumerate(data["actions"]):
        if not isinstance(raw, dict):
            raise ManifestError(f"Sync action at index {index} must be an object")
        kind = raw.get("kind")
        item_id = raw.get("item_id")
        payload = raw.get("payload")
        precondition = raw.get("precondition")
        if (
            not isinstance(kind, str)
            or not isinstance(item_id, str)
            or not isinstance(payload, dict)
            or not isinstance(precondition, dict)
        ):
            raise ManifestError(f"Sync action at index {index} is malformed")
        actions.append(SyncAction(kind, item_id, payload, precondition))
    digest = data.get("digest")
    manifest_fingerprint = data.get("manifest_fingerprint")
    snapshot_fingerprint = data.get("snapshot_fingerprint")
    manage_body = data.get("manage_body")
    transitions = data.get("transitions", {})
    if not isinstance(transitions, dict) or any(
        not isinstance(key, str) or not isinstance(value, dict)
        for key, value in transitions.items()
    ):
        raise ManifestError("Sync plan transitions must map item ids to field objects")
    held_remote_edits = data.get("held_remote_edits", [])
    if not isinstance(held_remote_edits, list) or any(
        not isinstance(entry, dict) for entry in held_remote_edits
    ):
        raise ManifestError("Sync plan held_remote_edits must be a list of objects")
    overwrite_remote_edits = data.get("overwrite_remote_edits", [])
    if not isinstance(overwrite_remote_edits, list) or any(
        not isinstance(entry, str) for entry in overwrite_remote_edits
    ):
        raise ManifestError("Sync plan overwrite_remote_edits must be a list of item ids")
    issue_closures = data.get("issue_closures", [])
    if not isinstance(issue_closures, list) or any(
        not isinstance(entry, dict) for entry in issue_closures
    ):
        raise ManifestError("Sync plan issue_closures must be a list of objects")
    undeclared_links = data.get("undeclared_links", [])
    if not isinstance(undeclared_links, list) or any(
        not isinstance(entry, dict) for entry in undeclared_links
    ):
        raise ManifestError("Sync plan undeclared_links must be a list of objects")
    if (
        not isinstance(digest, str)
        or not isinstance(manifest_fingerprint, str)
        or not isinstance(snapshot_fingerprint, str)
        or not isinstance(manage_body, bool)
        or _plan_digest(
            actions,
            manifest_fingerprint,
            snapshot_fingerprint,
            manage_body,
            transitions,
            held_remote_edits,
            overwrite_remote_edits,
            issue_closures,
            undeclared_links,
        )
        != digest
    ):
        raise ManifestError("Sync plan digest does not match its actions")
    return SyncPlan(
        actions=actions,
        digest=digest,
        manifest_fingerprint=manifest_fingerprint,
        snapshot_fingerprint=snapshot_fingerprint,
        manage_body=manage_body,
        transitions=transitions,
        held_remote_edits=held_remote_edits,
        overwrite_remote_edits=overwrite_remote_edits,
        issue_closures=issue_closures,
        undeclared_links=undeclared_links,
    )
