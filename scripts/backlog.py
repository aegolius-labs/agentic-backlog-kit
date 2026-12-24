from __future__ import annotations

import sys
from pathlib import Path


if sys.version_info < (3, 11):
    # Said here because importing the engine on an older Python fails with an
    # error about the engine's code. macOS still ships 3.9 as python3.
    raise SystemExit(
        "The backlog kit needs Python 3.11 or later; this is Python %d.%d."
        % sys.version_info[:2]
    )

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PLUGIN_ROOT / "src"
sys.path.insert(0, str(SOURCE_ROOT))

from agentic_backlog_kit.cli import main  # noqa: E402


raise SystemExit(main())
