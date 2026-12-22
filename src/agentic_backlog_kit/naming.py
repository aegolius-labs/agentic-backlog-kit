"""Human-readable names shared by a plan and its receipt (R39).

A name is a label for people. The digest remains the only thing that
authorizes an apply, and no digest covers the name, so naming or renaming a
plan never changes what a confirmation approves.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator, Mapping

from .execution import ApplyReceipt
from .manifest import ManifestError

CACHE_DIRECTORY = Path(".agentic-backlog/cache")
RECEIPT_DIRECTORY = Path(".agentic-backlog/receipts")
MAX_NAME_LENGTH = 80

_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# Windows refuses these as file names, whatever the extension.
_RESERVED = re.compile(r"con|prn|aux|nul|com[0-9]|lpt[0-9]")


def validate_name(name: Any) -> str:
    """Accept only a name that is also a safe file name on every platform."""

    if (
        not isinstance(name, str)
        or len(name) > MAX_NAME_LENGTH
        or not _NAME.fullmatch(name)
        or _RESERVED.fullmatch(name)
    ):
        raise ManifestError(
            f"Plan name {name!r} must be lowercase words and digits joined by "
            f"single hyphens, at most {MAX_NAME_LENGTH} characters, such as "
            "'add-login-stories'"
        )
    return name


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def suggest_name(kind: str, payload: Mapping[str, Any], *, today: str | None = None) -> str:
    """Name a plan from its date and content when the caller proposes no name."""

    actions = payload.get("actions") or []
    ids = list(
        dict.fromkeys(
            slug
            for action in actions
            if (slug := _slug(str(action.get("item_id") or "")))
        )
    )
    if not actions:
        subject = "no-changes"
    elif not ids:
        subject = f"{len(actions)}-change{'s' if len(actions) != 1 else ''}"
    elif len(ids) <= 2:
        subject = "-and-".join(ids)
    else:
        subject = f"{ids[0]}-and-{len(ids) - 1}-more"
    date = today or datetime.now(UTC).date().isoformat()
    # Leave room for the suffix that makes a repeated name unique.
    return f"{kind}-{date}-{subject}"[: MAX_NAME_LENGTH - 6].rstrip("-")


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _used_names(output: Path | None) -> Iterator[tuple[str, str | None]]:
    """Yield each name in the plan and receipt history.

    A plan yields its digest too, because planning again without any change
    gives the same plan, which may keep its name. A receipt yields no digest:
    once a plan has been applied, its name is spent. The plan about to be
    replaced at ``output`` is left out, so a plan can be revised in place.
    """

    replaced = output.resolve() if output is not None else None
    for path in sorted(CACHE_DIRECTORY.glob("*plan*.json")):
        if path.resolve() == replaced:
            continue
        data = _read(path)
        if isinstance(data.get("name"), str):
            yield data["name"], data.get("digest")
    for path in sorted(RECEIPT_DIRECTORY.glob("*.json")):
        yield path.stem.lower(), None
        recorded = _read(path).get("plan_name")
        if isinstance(recorded, str):
            yield recorded, None


def name_plan(
    kind: str,
    payload: dict[str, Any],
    *,
    name: str | None = None,
    output: str | None = None,
) -> dict[str, Any]:
    """Return the plan payload with a name no other plan or receipt uses."""

    if name is not None:
        validate_name(name)
    digest = payload["digest"]
    taken = {
        used
        for used, owner in _used_names(Path(output) if output else None)
        if owner is None or owner != digest
    }
    if name is None:
        base = suggest_name(kind, payload)
        name, number = base, 2
        while name in taken:
            name, number = f"{base}-{number}", number + 1
    elif name in taken:
        raise ManifestError(
            f"Plan name {name!r} is already used by another plan or receipt in "
            "this checkout; choose a different --name"
        )
    return {"name": name, **payload}


def plan_name(kind: str, raw_plan: Any) -> str:
    """Read a saved plan's name, or derive one for a plan written before R39."""

    if isinstance(raw_plan, dict) and "name" in raw_plan:
        return validate_name(raw_plan["name"])
    digest = raw_plan.get("digest") if isinstance(raw_plan, dict) else None
    return validate_name(f"{kind}-{_slug(str(digest or 'unnamed'))[:12].strip('-')}")


class ReceiptFile:
    """The one new file an apply journals to; it never replaces a receipt."""

    def __init__(self, name: str, requested: str | None = None) -> None:
        self.name = name
        self.started = False
        if requested is not None:
            self.path = Path(requested)
            if self.path.exists():
                raise ManifestError(
                    f"Receipt {self.path} already exists and is never overwritten. "
                    "Nothing was written to GitHub. Omit --receipt to name the "
                    "receipt after its plan, or choose a new path"
                )
            return
        self.path = RECEIPT_DIRECTORY / f"{name}.json"
        attempt = 2
        while self.path.exists():
            self.path = RECEIPT_DIRECTORY / f"{name}-attempt-{attempt}.json"
            attempt += 1

    def identity(self) -> dict[str, str]:
        return {"plan_name": self.name, "receipt": str(self.path)}

    def write(self, value: ApplyReceipt) -> ApplyReceipt:
        """Record progress. Every apply calls this before its first mutation."""

        named = replace(value, plan_name=self.name)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.started:
            # Claim the path exclusively, so of two applies racing for it the
            # loser stops here, before it has written anything to GitHub.
            try:
                self.path.open("x").close()
            except FileExistsError as exc:
                raise ManifestError(
                    f"Receipt {self.path} was just created by another apply. "
                    "Nothing was written to GitHub"
                ) from exc
            self.started = True
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(asdict(named), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)
        return named
