"""Report which copy of the kit is running.

Releases stamp the version only into the built wheel and sdist (see
`docs/release.md`). A checkout and every plugin install run from the
repository instead, where `__version__` is a fixed placeholder that is also
the number of a real, much older release. Reporting it would name the wrong
release, so an unstamped copy reports the commit it came from.
"""

from __future__ import annotations

import re
import subprocess
from functools import lru_cache
from pathlib import Path

from . import __version__

TREE_VERSION = "0.2.0"
"""What the repository declares; a build stamps the real version over it."""

_COMMIT = re.compile(r"[0-9a-f]{7,40}")


def describe_source(root: Path) -> str:
    """Name an unstamped copy: `source+COMMIT`, or `source` if unknown."""

    # Claude Code installs a plugin into a folder named after its commit.
    if _COMMIT.fullmatch(root.name):
        return f"source+{root.name[:12]}"
    # Only the kit's own repository counts, never one that encloses a copy.
    if (root / ".git").exists():
        try:
            described = subprocess.run(
                ["git", "-C", str(root), "describe", "--tags", "--always", "--dirty"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            described = ""
        if described:
            return f"source+{described}"[:64]
    return "source"


@lru_cache(maxsize=1)
def kit_version() -> str:
    """Return the release version, or where an unstamped copy came from."""

    if __version__ != TREE_VERSION:
        return __version__
    return describe_source(Path(__file__).resolve().parents[2])


__all__ = ["TREE_VERSION", "describe_source", "kit_version"]
