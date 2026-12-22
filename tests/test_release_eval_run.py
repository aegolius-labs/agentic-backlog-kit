"""Pin the one-command, all-hosts release evaluation (gate 8)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path, PurePosixPath, PureWindowsPath

from evals.installed_plugin.harness import EvaluationError
from evals.installed_plugin.release_run import (
    HOSTS,
    evidence,
    extract_release,
    preflight,
    redact_local_paths,
    run_release,
)

REPOSITORY = Path(__file__).resolve().parents[1]


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _repository(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir()
    _git("init", "-q", cwd=repo)
    _git("config", "user.email", "eval@example.invalid", cwd=repo)
    _git("config", "user.name", "eval", cwd=repo)
    (repo / "README.md").write_text("tagged\n", encoding="utf-8")
    _git("add", ".", cwd=repo)
    _git("commit", "-qm", "init", cwd=repo)
    _git("tag", "v9.9.9", cwd=repo)
    (repo / "README.md").write_text("local edit, not tagged\n", encoding="utf-8")
    return repo


def _found(name: str) -> str | None:
    return f"/bin/{name}" if name in {"claude", "codex", "agy"} else None


def _version(command, cwd, env=None):
    return subprocess.CompletedProcess(command, 0, stdout=f"{Path(command[0]).name} 1.2.3\n", stderr="")


def _passing(release: Path, output: Path, tag: str) -> dict:
    assert (release / "README.md").read_text(encoding="utf-8") == "tagged\n"
    return {"passed": True, "by_status": {"pass": 2}, "results": [{"case_id": "a", "status": "pass"}, {"case_id": "b", "status": "pass"}]}


class ExtractReleaseTests(unittest.TestCase):
    def test_extracts_the_tagged_tree_not_the_working_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repository(Path(tmp))
            commit = extract_release(repo, "v9.9.9", Path(tmp) / "out" / "release")
            self.assertEqual(len(commit), 40)
            self.assertEqual((Path(tmp) / "out" / "release" / "README.md").read_text(encoding="utf-8"), "tagged\n")
            self.assertFalse((Path(tmp) / "out" / "release.zip").exists())

    def test_unknown_tag_stops_with_a_fetch_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repository(Path(tmp))
            with self.assertRaisesRegex(EvaluationError, "git fetch --tags"):
                extract_release(repo, "v0.0.0-missing", Path(tmp) / "release")


class PreflightTests(unittest.TestCase):
    def test_records_versions_and_install_hints(self) -> None:
        found = preflight(HOSTS, which=lambda name: "/bin/claude" if name == "claude" else None, run=_version)
        self.assertEqual(found["claude-code"]["version"], "claude 1.2.3")
        self.assertFalse(found["codex"]["found"])
        self.assertIn("codex login", found["codex"]["hint"])
        self.assertIn("agy", found["antigravity"]["hint"])

    def test_rejects_an_unknown_host(self) -> None:
        with self.assertRaises(EvaluationError):
            preflight(["cursor"], which=_found, run=_version)


class RunReleaseTests(unittest.TestCase):
    def test_all_hosts_passing_meets_the_gate_and_writes_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repository(Path(tmp))
            output = Path(tmp) / "run"
            summary = run_release(
                repo, "v9.9.9", output,
                lanes={host: _passing for host in HOSTS},
                which=_found, run=_version, today="2026-12-14",
            )
            self.assertTrue(summary["gate_met"])
            for host in HOSTS:
                record = json.loads((output / f"evidence.{host}-v9.9.9.json").read_text(encoding="utf-8"))
                self.assertEqual(record["plugin"]["release"], "v9.9.9")
                self.assertEqual(record["executor_mode"], "mcp_unavailable")
                self.assertTrue(record["summary"]["passed"])
            written = json.loads((output / "release-summary.json").read_text(encoding="utf-8"))
            self.assertEqual(written, summary)

    def test_a_missing_deferred_host_does_not_block_the_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repository(Path(tmp))
            summary = run_release(
                repo, "v9.9.9", Path(tmp) / "run",
                lanes={host: _passing for host in HOSTS},
                which=lambda name: None if name.startswith("agy") else _found(name),
                run=_version, today="2026-12-14",
            )
            self.assertTrue(summary["gate_met"])
            self.assertEqual(summary["gate_hosts"], ["claude-code"])
            self.assertEqual(summary["hosts"]["antigravity"]["status"], "not_run")

    def test_claude_code_alone_meets_the_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repository(Path(tmp))
            summary = run_release(
                repo, "v9.9.9", Path(tmp) / "run", hosts=["claude-code"],
                lanes={"claude-code": _passing}, which=_found, run=_version, today="2026-12-14",
            )
            self.assertTrue(summary["gate_met"])

    def test_a_run_without_claude_code_never_meets_the_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repository(Path(tmp))
            summary = run_release(
                repo, "v9.9.9", Path(tmp) / "run", hosts=["codex"],
                lanes={"codex": _passing}, which=_found, run=_version, today="2026-12-14",
            )
            self.assertEqual(summary["hosts"]["codex"]["status"], "pass")
            self.assertFalse(summary["gate_met"])

    def test_claude_code_missing_fails_the_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repository(Path(tmp))
            summary = run_release(
                repo, "v9.9.9", Path(tmp) / "run",
                lanes={host: _passing for host in HOSTS},
                which=lambda name: None if name.startswith("claude") else _found(name),
                run=_version, today="2026-12-14",
            )
            self.assertFalse(summary["gate_met"])

    def test_a_lane_error_is_recorded_and_other_hosts_still_run(self) -> None:
        def broken(release: Path, output: Path, tag: str) -> dict:
            raise EvaluationError("plugin not installed")

        with tempfile.TemporaryDirectory() as tmp:
            repo = _repository(Path(tmp))
            summary = run_release(
                repo, "v9.9.9", Path(tmp) / "run",
                lanes={"claude-code": _passing, "codex": broken, "antigravity": _passing},
                which=_found, run=_version, today="2026-12-14",
            )
            self.assertEqual(summary["hosts"]["codex"]["status"], "error")
            self.assertIn("plugin not installed", summary["hosts"]["codex"]["error"])
            self.assertEqual(summary["hosts"]["antigravity"]["status"], "pass")
            self.assertTrue(summary["gate_met"])

    def test_a_failing_case_fails_the_host(self) -> None:
        def one_fail(release: Path, output: Path, tag: str) -> dict:
            return {"passed": False, "by_status": {"pass": 1, "fail": 1}, "results": []}

        with tempfile.TemporaryDirectory() as tmp:
            repo = _repository(Path(tmp))
            summary = run_release(
                repo, "v9.9.9", Path(tmp) / "run",
                lanes={"claude-code": one_fail, "codex": _passing, "antigravity": one_fail},
                which=_found, run=_version, today="2026-12-14",
            )
            self.assertEqual(summary["hosts"]["antigravity"]["status"], "fail")
            self.assertFalse(summary["gate_met"])


class RedactLocalPathsTests(unittest.TestCase):
    def test_every_spelling_of_a_local_path_is_replaced(self) -> None:
        output = PureWindowsPath(r"X:\runs\v1")
        home = PureWindowsPath(r"C:\Users\Jo Doe")
        for written, expected in (
            (r"python X:\runs\v1\release\a.py", r"python <run>\release\a.py"),
            (r'"x:\\runs\\v1\\release"', r'"<run>\\release"'),
            ("X:/runs/v1/release", "<run>/release"),
            ("/x/runs/v1/release", "<run>/release"),
            (r"C:\Users\Jo Doe\AppData", r"<home>\AppData"),
            (r"C:\Users\JODOE~1\AppData", r"<home>\AppData"),
            ("/c/Users/other/x", "<home>/x"),
            ("/home/me/x", "<home>/x"),
            ("X:/runs/v10 and users/roles", "X:/runs/v10 and users/roles"),
        ):
            with self.subTest(written=written):
                redacted = redact_local_paths({"a": [written, 1]}, output, home)
                self.assertEqual({"a": [expected, 1]}, redacted)

    def test_posix_paths(self) -> None:
        redacted = redact_local_paths(
            "/tmp/run/release /root/.x", PurePosixPath("/tmp/run"), PurePosixPath("/root")
        )
        self.assertEqual("<run>/release <home>/.x", redacted)


class EvidenceShapeTests(unittest.TestCase):
    def test_matches_the_committed_claude_code_evidence_keys(self) -> None:
        committed = json.loads(
            (REPOSITORY / "evals" / "installed_plugin" / "evidence.claude-code-v0.18.0.json").read_text(encoding="utf-8")
        )
        record = evidence("claude-code", "v1.0.0", "a" * 40, "2.1.346", {"passed": True, "by_status": {}, "results": []}, "2026-12-14")
        shared = {"lane", "story", "run_date", "host", "plugin", "executor_mode", "github_credentials", "summary", "results", "schema_version"}
        self.assertTrue(shared <= set(committed))
        self.assertTrue(shared <= set(record))
        self.assertEqual(record["plugin"], {"release": "v1.0.0", "commit": "a" * 12})


if __name__ == "__main__":
    unittest.main()
