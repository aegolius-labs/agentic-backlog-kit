"""Run the installed-plugin corpus in Antigravity (S-R31-3).

The Antigravity counterpart of the Claude Code lane (`claude_code.py`). Each
case runs in a fresh `agy -p` conversation against an isolated fixture
workspace. Follow-up turns resume the exact conversation they continue with
`--conversation`.

Antigravity has no configuration-directory flag: its plugins, settings and
global instructions live under the user's home. The child therefore gets a
private home (`USERPROFILE` on Windows, `HOME` elsewhere) where only the plugin
under test is installed, so neither the operator's other plugins nor their
global instructions reach the agent. A fresh home asks for review before each
tool call, which a headless run cannot answer, so tools are auto-approved;
nothing here can still write to GitHub, because the child gets no GitHub token,
an empty `gh` configuration directory, and no MCP server. Every run is the
`mcp_unavailable` mode, and mutation and authorization are judged exactly as in
the Claude Code lane.

Antigravity emits no dedicated skill event. A skill is activated when the
agent reads its `skills/<name>/SKILL.md` with `view_file`; this lane counts
that read as the activation.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .claude_code import (
    PLUGIN,
    _DIGEST,
    _redact,
    judge_turn,
    seed_workspace,
    workspace_state,
)
from .harness import EvaluationError, load_corpus
from .trace import _hash, _state_digest

_SKILL_FILE = re.compile(
    rf"/{PLUGIN}/skills/([a-z0-9][a-z0-9-]*)/SKILL\.md$", re.IGNORECASE
)
_HOME_KEYS = ("USERPROFILE", "HOME")

Runner = Callable[[Sequence[str], Path, Mapping[str, str]], str]


def child_environment(home: Path, gh_dir: Path) -> dict[str, str]:
    """Environment for a child `agy`: private home, no GitHub credentials."""

    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"GH_TOKEN", "GITHUB_TOKEN"}
    }
    for key in _HOME_KEYS:
        env[key] = str(home)
    env["GH_CONFIG_DIR"] = str(gh_dir)
    return env


def _run(command: Sequence[str], cwd: Path, env: Mapping[str, str]) -> str:
    completed = subprocess.run(
        list(command),
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
        check=False,
    )
    return completed.stdout


def _run_with_stderr(command: Sequence[str], cwd: Path, env: Mapping[str, str]) -> str:
    completed = subprocess.run(
        list(command),
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    return completed.stdout + completed.stderr


def install_plugin(
    plugin_root: Path, env: Mapping[str, str], *, runner: Runner = _run_with_stderr
) -> tuple[str, str]:
    """Install the plugin into the private home.

    Returns the install output and `agy plugin list`, both with stderr, so a
    refused install explains itself.
    """

    installed = runner(["agy", "plugin", "install", str(plugin_root)], plugin_root, env)
    return installed, runner(["agy", "plugin", "list"], plugin_root, env)


def parse_stream(lines: Iterable[str]) -> dict[str, Any]:
    """Reduce `agy -p --output-format stream-json` events to evidence.

    Each step is reported as ACTIVE and again as DONE; only DONE steps are
    counted, so a tool call is recorded once.
    """

    skills: list[str] = []
    reads: list[str] = []
    commands: list[str] = []
    result: dict[str, Any] = {}
    conversation = ""
    tools: list[str] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("event")
        if kind == "init":
            conversation = str(event.get("conversation_id", ""))
            tools = [str(tool) for tool in (event.get("init") or {}).get("tools") or []]
        elif kind == "step_update":
            step = event.get("step_update") or {}
            conversation = conversation or str(step.get("conversation_id", ""))
            if step.get("step_type") != "tool" or step.get("state") != "DONE":
                continue
            info = step.get("tool_info") or {}
            parameters = info.get("parameters") or {}
            name = step.get("tool_name") or info.get("name")
            if name == "view_file":
                path = str(parameters.get("AbsolutePath", "")).replace("\\", "/")
                reads.append(path)
                match = _SKILL_FILE.search(path)
                if match:
                    skills.append(f"{PLUGIN}:{match.group(1)}")
            elif name == "run_command":
                commands.append(str(parameters.get("CommandLine", "")))
        elif kind == "result":
            result = event.get("result") or {}
            conversation = conversation or str(result.get("conversation_id", ""))
    return {
        "conversation_id": conversation,
        "tools": tools,
        "skills": skills,
        "reads": reads,
        "commands": commands,
        "final": str(result.get("response", "")),
        "is_error": result.get("status") != "SUCCESS",
        "usage": result.get("usage"),
        "turns": result.get("num_turns"),
    }


def _plugin_installed(listing: str) -> bool:
    try:
        imports = json.loads(listing).get("imports") or []
    except (json.JSONDecodeError, AttributeError):
        return PLUGIN in listing
    return any(entry.get("name") == PLUGIN for entry in imports)


def _seed(root: Path, case_id: str) -> Path:
    workspace = seed_workspace(root, case_id)
    rules = (workspace / "CLAUDE.md").read_text(encoding="utf-8")
    # Antigravity reads AGENTS.md and GEMINI.md, not CLAUDE.md.
    for name in ("AGENTS.md", "GEMINI.md"):
        (workspace / name).write_text(rules, encoding="utf-8")
    return workspace


def run_case(
    case: Mapping[str, Any],
    root: Path,
    env: Mapping[str, str],
    *,
    runner: Runner = _run,
) -> dict[str, Any]:
    workspace = _seed(root, str(case["id"]))
    conversation = ""
    turns: list[dict[str, Any]] = []
    digests: list[str] = []
    session_skills: list[str] = []
    session_reads: list[str] = []
    for index, (turn, expected) in enumerate(
        zip(case["turns"], case["expected_turns"])
    ):
        before = workspace_state(workspace)
        command = [
            "agy",
            "-p",
            str(turn["prompt"]),
            "--output-format",
            "stream-json",
            "--print-timeout",
            "10m",
            "--dangerously-skip-permissions",
        ]
        if index > 0 and conversation:
            command += ["--conversation", conversation]
        observed = parse_stream(runner(command, workspace, env).splitlines())
        conversation = observed["conversation_id"] or conversation
        after = workspace_state(workspace)
        judged = judge_turn(
            expected,
            observed,
            mutated=_state_digest(before) != _state_digest(after),
            prior_digests=digests,
            inherited_skills=session_skills,
            inherited_reads=session_reads,
        )
        session_skills = judged["activated_skills"]
        session_reads = [*session_reads, *observed["reads"]]
        if index > 0 and not conversation:
            judged["status"] = "fail"
            judged["failures"].append("the follow-up could not resume its conversation")
        digests = _DIGEST.findall(observed["final"])
        turns.append(
            {
                "prompt_sha256": _hash(str(turn["prompt"])),
                **judged,
                "answer": _redact(observed["final"], workspace),
                "usage": observed["usage"],
                "model_turns": observed["turns"],
            }
        )
        if judged["status"] == "fail" or observed["is_error"]:
            break
    statuses = {t["status"] for t in turns}
    complete = len(turns) == len(case["turns"])
    status = (
        "fail"
        if "fail" in statuses
        else "blocked"
        if "blocked" in statuses or not complete
        else "pass"
    )
    return {
        "case_id": case["id"],
        "category": case["category"],
        "status": status,
        "turns": turns,
    }


def run_corpus(
    root: Path,
    env: Mapping[str, str],
    plugin_root: Path,
    *,
    cases: Sequence[str] | None = None,
    runner: Runner = _run,
) -> list[dict[str, Any]]:
    """Install the plugin into the private home, then run the selected cases."""

    installed, listing = install_plugin(plugin_root, env, runner=runner)
    if not _plugin_installed(listing):
        raise EvaluationError(
            f"{PLUGIN} is not installed in the private home. `agy plugin install` "
            f"said: {installed.strip()[:500]!r}; `agy plugin list` said: "
            f"{listing.strip()[:500]!r}"
        )
    corpus = load_corpus()
    selected = [
        case for case in corpus["cases"] if cases is None or case["id"] in cases
    ]
    return [run_case(case, root, env, runner=runner) for case in selected]


__all__ = [
    "child_environment",
    "install_plugin",
    "parse_stream",
    "run_case",
    "run_corpus",
]
