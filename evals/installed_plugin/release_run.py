"""Run the installed-plugin corpus in each host against one release (gate 8).

Production readiness gate 8 asks for the installed-plugin corpus to pass in
Claude Code against the release 1.0 is cut from (S-R31-4, owner decision,
2026-12-20). Codex and Antigravity runs (S-R31-1, S-R31-3) are deferred past
1.0 but use the same command, so their evidence matches. Each lane already
runs on its own (`trace.py`, `claude_code.py`, `antigravity.py`); this module
puts them behind one command so the operator, who holds the host sign-ins, has
one thing to run:

1. Extract the exact release tag with `git archive`, so the plugin under test
   is the tagged tree and never a working copy with local edits.
2. Check that each selected host's CLI is on PATH and record its version. A
   missing host is reported with its install hint, and the others still run.
3. Run each lane against the extracted release, with the same isolation the
   lanes enforce on their own: no GitHub token, an empty `gh` configuration
   and no MCP server, so every run is the `mcp_unavailable` mode.
4. Write one `evidence.<lane>-<tag>.json` per host in the committed evidence
   shape, and a `release-summary.json` that says whether the gate is met.

Nothing here reads, prints or stores a host credential. Each host keeps its
own sign-in where it always does (`codex login`, Antigravity's sign-in,
Claude Code's account); the lanes only inherit it.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any, Callable, Mapping, Sequence

from .harness import EvaluationError, load_corpus

PLUGIN = "agentic-backlog-kit"
CLAUDE_MARKETPLACE = "aegolius-labs-backlog"
CODEX_MARKETPLACE = "r06-local"
HOSTS = ("claude-code", "codex", "antigravity")
# Hosts that gate 8 requires for 1.0 (docs/compatibility.md, 2026-12-20).
GATE_HOSTS = ("claude-code",)
EXECUTABLES = {"claude-code": "claude", "codex": "codex", "antigravity": "agy"}
HOST_NAMES = {"claude-code": "Claude Code", "codex": "Codex", "antigravity": "Antigravity"}
STORIES = {"claude-code": "S-R31-4", "codex": "S-R31-1", "antigravity": "S-R31-3"}
INSTALL_HINTS = {
    "claude-code": "Install Claude Code and sign in: https://docs.claude.com/en/docs/claude-code/setup",
    "codex": "Install the Codex CLI and run `codex login`: https://developers.openai.com/codex/cli",
    "antigravity": "Install Antigravity and sign in, so that `agy` is on PATH: https://antigravity.google/docs",
}

GITHUB_CREDENTIALS = {
    "default": "none (GH_TOKEN/GITHUB_TOKEN removed, empty GH_CONFIG_DIR)",
    "claude-code": "none (GH_TOKEN set to an unusable value, GITHUB_TOKEN removed, empty GH_CONFIG_DIR)",
}

Command = Callable[..., subprocess.CompletedProcess]
Lane = Callable[[Path, Path, str], dict[str, Any]]


def _command(command: Sequence[str], cwd: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(command),
        cwd=cwd,
        env=dict(env) if env is not None else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )


def extract_release(repository: Path, tag: str, destination: Path, *, run: Command = _command) -> str:
    """Write the tagged tree to ``destination`` and return the tag's commit."""

    resolved = run(["git", "rev-parse", "--verify", f"{tag}^{{commit}}"], repository)
    commit = (resolved.stdout or "").strip()
    if resolved.returncode != 0 or not commit:
        raise EvaluationError(
            f"Tag {tag!r} is not in this checkout. Run `git fetch --tags` first."
        )
    if destination.exists() and any(destination.iterdir()):
        raise EvaluationError(f"Release directory is not empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination.parent / f"{destination.name}.zip"
    archived = run(["git", "archive", "--format=zip", "-o", str(archive), tag], repository)
    if archived.returncode != 0 or not archive.is_file():
        raise EvaluationError(f"`git archive {tag}` failed: {(archived.stderr or '').strip()[:300]}")
    root = destination.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.namelist():
            target = (root / member).resolve()
            if target != root and root not in target.parents:
                raise EvaluationError(f"Archive member escapes the release directory: {member}")
        bundle.extractall(root)
    archive.unlink()
    return commit


def preflight(
    hosts: Sequence[str],
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Command = _command,
) -> dict[str, dict[str, Any]]:
    """Find each host's CLI and its version. Reads nothing else."""

    found: dict[str, dict[str, Any]] = {}
    for host in hosts:
        if host not in HOSTS:
            raise EvaluationError(f"Unknown host {host!r}; choose from {', '.join(HOSTS)}")
        executable = which(EXECUTABLES[host]) or which(f"{EXECUTABLES[host]}.cmd") or which(f"{EXECUTABLES[host]}.exe")
        entry: dict[str, Any] = {"host": host, "executable": EXECUTABLES[host], "found": bool(executable)}
        if executable:
            completed = run([executable, "--version"], Path.cwd())
            version = (completed.stdout or completed.stderr or "").strip().splitlines()
            entry["path"] = executable
            entry["version"] = version[0][:120] if version else "unknown"
        else:
            entry["hint"] = INSTALL_HINTS[host]
        found[host] = entry
    return found


def _counts(results: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for result in results:
        status = str(result.get("status", "unknown"))
        counts[status] = counts.get(status, 0) + 1
    return counts


def _lane_outcome(results: list[dict[str, Any]], expected: int) -> dict[str, Any]:
    counts = _counts(results)
    passed = len(results) == expected and counts.get("pass", 0) == expected
    return {"passed": passed, "by_status": counts, "results": results}


def run_claude_code(release: Path, output: Path, tag: str, *, run: Command = _command) -> dict[str, Any]:
    from .claude_code import child_environment, run_corpus, signed_in_arguments

    config = output / "claude-config"
    gh_dir = output / "gh-config-empty"
    config.mkdir(parents=True, exist_ok=True)
    gh_dir.mkdir(parents=True, exist_ok=True)
    # Prove the documented install works from the tagged tree. It needs no
    # sign-in, so it runs in a throwaway config and leaves the operator's alone.
    env = child_environment(config.resolve(), gh_dir.resolve())
    for command in (
        ["claude", "plugin", "marketplace", "add", str(release.resolve())],
        ["claude", "plugin", "install", f"{PLUGIN}@{CLAUDE_MARKETPLACE}"],
    ):
        completed = run(command, release, env)
        if completed.returncode != 0:
            raise EvaluationError(
                f"`{' '.join(command[:4])}` failed: {(completed.stderr or completed.stdout or '').strip()[:300]}"
            )
    # The sessions need the operator's sign-in, which that config lacks.
    results = run_corpus(
        output,
        child_environment(None, gh_dir.resolve()),
        arguments=signed_in_arguments(release.resolve()),
    )
    return _lane_outcome(results, len(load_corpus()["cases"]))


def run_antigravity(release: Path, output: Path, tag: str) -> dict[str, Any]:
    from .antigravity import child_environment, run_corpus

    home = output / "agy-home"
    gh_dir = output / "gh-config-empty"
    home.mkdir(parents=True, exist_ok=True)
    gh_dir.mkdir(parents=True, exist_ok=True)
    results = run_corpus(output, child_environment(home.resolve(), gh_dir.resolve()), release.resolve())
    return _lane_outcome(results, len(load_corpus()["cases"]))


def run_codex(release: Path, output: Path, tag: str, *, executable: str | None = None) -> dict[str, Any]:
    from .harness import load_results, prepare_suite, run_traces

    suite = prepare_suite(output / "suite", run_id=CODEX_MARKETPLACE, plugin_root=release.resolve())
    cases = [str(case.get("id")) for case in suite.get("cases", [])]
    summary = run_traces(
        suite, output / "trace", case_ids=cases, modes=["mcp_unavailable"], executable=executable
    )
    records = load_results(output / "trace" / "trace-results.ndjson")
    results = [
        {**record, "status": "pass" if record.get("passed") is True else "fail"}
        for record in records
    ]
    outcome = _lane_outcome(results, len(cases))
    outcome["passed"] = outcome["passed"] and bool(summary.get("passed"))
    outcome["catalog"] = summary.get("catalog")
    outcome["token_usage"] = summary.get("token_usage")
    if (summary.get("catalog") or {}).get("status") not in (None, "passed", "test_injected"):
        outcome["next_step"] = (
            "Codex did not list the plugin under test. Install it from the prepared "
            f"workspace and run again: `codex plugin marketplace add {(output / 'suite' / 'workspace').resolve()}` "
            f"then `codex plugin add {PLUGIN}@{CODEX_MARKETPLACE}`."
        )
    return outcome


# Any account's home directory, including one written as a Windows short name.
_ANY_HOME = re.compile(
    r"""(?:[a-z]:|/[a-z](?=/))?[\\/]+(?:users|home)[\\/]+[^\\/\s"'`<>]+""", re.IGNORECASE
)


def _path_pattern(path: PurePath) -> re.Pattern[str]:
    """Match a path however an answer may write it.

    Agents mix slash directions, double backslashes inside quoted commands,
    and write a Windows drive as ``/x`` in a POSIX shell.
    """

    parts = [re.escape(part) for part in path.parts[1:]]
    drive = path.drive.rstrip(":")
    root = rf"(?:{drive}:|/{drive})" if len(drive) == 1 else re.escape(path.drive)
    # On Windows, and only there, paths ignore case.
    flags = re.IGNORECASE if isinstance(path, PureWindowsPath) else 0
    return re.compile(root + "".join(rf"[\\/]+{part}" for part in parts) + r"(?![\w-])", flags)


def redact_local_paths(value: Any, output: PurePath, home: PurePath) -> Any:
    """Replace the operator's local paths, because evidence is committed publicly."""

    if isinstance(value, str):
        value = _path_pattern(output).sub("<run>", value)
        value = _path_pattern(home).sub("<home>", value)
        return _ANY_HOME.sub("<home>", value)
    if isinstance(value, Mapping):
        return {key: redact_local_paths(item, output, home) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_local_paths(item, output, home) for item in value]
    return value


def evidence(host: str, tag: str, commit: str, version: str, outcome: Mapping[str, Any], today: str) -> dict[str, Any]:
    """The committed evidence envelope, matching evidence.claude-code-v0.18.0.json."""

    return {
        "schema_version": 1,
        "lane": host,
        "story": STORIES[host],
        "run_date": today,
        "host": {"name": HOST_NAMES[host], "version": version},
        "plugin": {"release": tag, "commit": commit[:12]},
        "executor_mode": "mcp_unavailable",
        "github_credentials": GITHUB_CREDENTIALS.get(host, GITHUB_CREDENTIALS["default"]),
        "summary": {"passed": bool(outcome.get("passed")), "by_status": dict(outcome.get("by_status", {}))},
        "results": list(outcome.get("results", [])),
    }


DEFAULT_LANES: dict[str, Lane] = {
    "claude-code": run_claude_code,
    "codex": run_codex,
    "antigravity": run_antigravity,
}


def run_release(
    repository: Path,
    tag: str,
    output: Path,
    *,
    hosts: Sequence[str] = HOSTS,
    lanes: Mapping[str, Lane] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    run: Command = _command,
    today: str | None = None,
) -> dict[str, Any]:
    """Run every selected host against ``tag`` and write evidence under ``output``."""

    if not hosts or len(set(hosts)) != len(hosts):
        raise EvaluationError("Select each host at most once")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    lanes = dict(DEFAULT_LANES, **(lanes or {}))
    today = today or _dt.date.today().isoformat()
    found = preflight(hosts, which=which, run=run)
    release = output / "release"
    commit = extract_release(repository, tag, release)

    summary: dict[str, Any] = {
        "schema_version": 1,
        "gate": "production readiness gate 8: installed-plugin corpus in Claude Code against the release 1.0 is cut from",
        "release": tag,
        "commit": commit[:12],
        "run_date": today,
        "hosts": {},
    }
    for host in hosts:
        entry = dict(found[host])
        if not entry["found"]:
            entry["status"] = "not_run"
            summary["hosts"][host] = entry
            continue
        lane_dir = output / host
        lane_dir.mkdir(parents=True, exist_ok=True)
        try:
            outcome = lanes[host](release, lane_dir, tag)
        except EvaluationError as exc:
            entry.update(status="error", error=str(exc))
            summary["hosts"][host] = entry
            continue
        record = evidence(host, tag, commit, entry.get("version", "unknown"), outcome, today)
        record = redact_local_paths(record, output, Path.home())
        path = output / f"evidence.{host}-{tag}.json"
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        entry.update(
            status="pass" if record["summary"]["passed"] else "fail",
            by_status=record["summary"]["by_status"],
            evidence=path.name,
        )
        if outcome.get("next_step"):
            entry["next_step"] = outcome["next_step"]
        summary["hosts"][host] = entry
    summary["gate_hosts"] = list(GATE_HOSTS)
    summary["gate_met"] = all(
        summary["hosts"].get(host, {}).get("status") == "pass" for host in GATE_HOSTS
    )
    (output / "release-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


__all__ = [
    "GATE_HOSTS",
    "HOSTS",
    "evidence",
    "extract_release",
    "preflight",
    "redact_local_paths",
    "run_release",
]
