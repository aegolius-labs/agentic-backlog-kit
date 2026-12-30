"""What a first run can settle before GitHub is changed or a person is asked."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from .github import GitHubAccessError

STATE_DIR = ".agentic-backlog"
_IGNORED = (
    "# Written by Agentic Backlog Kit. Only manifest.json is meant to be committed.\n"
    "cache/\nreceipts/\nevals/\n*.lock\n*.tmp\n"
)
_GITHUB_REMOTE = re.compile(
    r"^(?:https?://(?:[^/@]+@)?|ssh://git@|git@)(?:www\.)?github\.com(?::\d+)?[/:]"
    r"(?P<owner>[^/]+)/(?P<repository>[^/]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)


def repository_from_remote(root: str | Path = ".") -> tuple[str, str] | None:
    """The owner and name in the clone's `origin`, or None if it names neither."""

    try:
        result = subprocess.run(
            ["git", "-C", str(root), "remote", "get-url", "origin"],
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    match = _GITHUB_REMOTE.match((result.stdout or "").strip())
    if result.returncode != 0 or not match:
        return None
    return match["owner"], match["repository"]


def require_repository_access(transport: Any, owner: str, repository: str) -> None:
    """Refuse a repository the first applies would fail on, naming every reason.

    Each of these lets a plan be made and reviewed, then stops an apply after it
    has started writing. A fact GitHub does not report is not a problem.
    """

    data, headers = transport.rest_with_headers("GET", f"/repos/{owner}/{repository}")
    problems: list[str] = []
    if data.get("archived") is True:
        problems.append("The repository is archived, so GitHub refuses every write to it")
    elif (data.get("permissions") or {}).get("push") is False:
        problems.append(
            "This account cannot write to the repository; ask its owner for the Write role"
        )
    if data.get("has_issues") is False:
        fork = ", GitHub's default for a fork" if data.get("fork") else ""
        problems.append(
            f"Issues are turned off{fork}; turn them on "
            f"at https://github.com/{owner}/{repository}/settings under Features"
        )
    # Only classic tokens and `gh` logins report scopes. For the others GitHub
    # sends the header empty or not at all, which says nothing.
    reported = next(
        (value for name, value in headers.items() if name.lower() == "x-oauth-scopes"), ""
    )
    scopes = {scope.strip() for scope in reported.split(",") if scope.strip()}
    if scopes:
        needed = []
        if "repo" not in scopes and (data.get("private") or "public_repo" not in scopes):
            needed.append("repo")
        if "project" not in scopes:
            needed.append("project")
        if needed:
            problems.append(
                f"The GitHub login lacks the {' and '.join(needed)} scope"
                f"{'s' if len(needed) > 1 else ''}; with gh, run "
                f"`gh auth refresh -s {','.join(needed)}`"
            )
    if problems:
        raise GitHubAccessError(
            f"{owner}/{repository} is not ready, and nothing was written. "
            + ". ".join(problems)
            + "."
        )


def ignore_generated_files(manifest_path: str | Path) -> str | None:
    """Keep plans, caches and receipts out of commits, without the user's own file.

    The rules go inside the kit's directory. An existing file there is left as
    it is, and a manifest kept somewhere else gets none.
    """

    directory = Path(manifest_path).parent
    target = directory / ".gitignore"
    if directory.name != STATE_DIR or target.exists():
        return None
    target.write_text(_IGNORED, encoding="utf-8")
    return target.as_posix()
