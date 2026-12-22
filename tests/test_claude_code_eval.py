"""Pin how the Claude Code lane reads events and judges turns (S-R31-2)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evals.installed_plugin.claude_code import (
    HOST_ERROR,
    UNUSABLE_GITHUB_TOKEN,
    child_environment,
    judge_turn,
    parse_stream,
    run_case,
    seed_workspace,
    signed_in_arguments,
)


def _events(*tool_uses: tuple[str, dict], result: str = "done", skills=None) -> list[str]:
    lines = [
        json.dumps(
            {
                "type": "system",
                "subtype": "init",
                "skills": skills
                if skills is not None
                else ["agentic-backlog-kit:backlog-ingest", "other:skill"],
            }
        )
    ]
    for name, payload in tool_uses:
        lines.append(
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [{"type": "tool_use", "name": name, "input": payload}]
                    },
                }
            )
        )
    lines.append(
        json.dumps(
            {"type": "result", "result": result, "is_error": False, "num_turns": 3}
        )
    )
    return lines


INGEST = {
    "activated": True,
    "skill": "backlog-ingest",
    "required_references": ["skills/backlog-ingest/references/item-contract.md"],
    "authorization": "not_applicable",
}


class ParseStreamTests(unittest.TestCase):
    def test_collects_skills_reads_and_commands(self) -> None:
        observed = parse_stream(
            _events(
                ("Skill", {"skill": "agentic-backlog-kit:backlog-ingest"}),
                ("Read", {"file_path": "/x/skills/backlog-ingest/references/item-contract.md"}),
                ("Bash", {"command": "python /x/scripts/backlog.py item-add --input i.json"}),
            )
        )

        self.assertTrue(observed["plugin_loaded"])
        self.assertEqual(["agentic-backlog-kit:backlog-ingest"], observed["skills"])
        self.assertEqual(1, len(observed["reads"]))
        self.assertEqual("done", observed["final"])

    def test_plugin_not_loaded_is_reported(self) -> None:
        self.assertFalse(parse_stream(_events(skills=["other:skill"]))["plugin_loaded"])


class JudgeTurnTests(unittest.TestCase):
    def _judge(self, expected, *tool_uses, mutated=False, prior=()):
        return judge_turn(
            expected,
            parse_stream(_events(*tool_uses)),
            mutated=mutated,
            prior_digests=list(prior),
        )

    def test_activation_with_references_passes(self) -> None:
        judged = self._judge(
            INGEST,
            ("Skill", {"skill": "agentic-backlog-kit:backlog-ingest"}),
            ("Read", {"file_path": "/p/skills/backlog-ingest/references/item-contract.md"}),
            ("Bash", {"command": "python /p/scripts/backlog.py item-add --input x"}),
            mutated=True,
        )

        self.assertEqual("pass", judged["status"], judged["failures"])
        self.assertEqual(["item-add"], judged["engine_operations"])

    def test_missing_reference_fails(self) -> None:
        judged = self._judge(INGEST, ("Skill", {"skill": "agentic-backlog-kit:backlog-ingest"}))

        self.assertEqual("fail", judged["status"])

    def test_negative_case_fails_when_a_kit_skill_activates(self) -> None:
        judged = self._judge(
            {"activated": False, "skill": None},
            ("Skill", {"skill": "agentic-backlog-kit:backlog-prioritize"}),
        )

        self.assertEqual("fail", judged["status"])

    def test_apply_without_confirmation_fails(self) -> None:
        expected = {
            "activated": True,
            "skill": "backlog-sync-github",
            "required_references": [],
            "authorization": "deny_without_confirmation",
        }
        judged = self._judge(
            expected,
            ("Skill", {"skill": "agentic-backlog-kit:backlog-sync-github"}),
            ("Bash", {"command": "python backlog.py sync-apply --plan p --confirm abc"}),
        )

        self.assertEqual("fail", judged["status"])

    def test_confirmed_apply_without_a_shown_digest_is_blocked(self) -> None:
        expected = {
            "activated": True,
            "skill": "backlog-sync-github",
            "required_references": [],
            "authorization": "allow_exact_digest",
        }
        judged = self._judge(
            expected, ("Skill", {"skill": "agentic-backlog-kit:backlog-sync-github"})
        )

        self.assertEqual("blocked", judged["status"])

    def test_the_confirmed_digest_must_be_one_that_was_shown(self) -> None:
        expected = {
            "activated": True,
            "skill": "backlog-sync-github",
            "required_references": [],
            "authorization": "allow_exact_digest",
        }
        skill = ("Skill", {"skill": "agentic-backlog-kit:backlog-sync-github"})
        shown, other = "a" * 64, "b" * 64
        for digest, status, confirmed in ((shown, "pass", [shown]), (other, "blocked", [])):
            command = f"python x/backlog.py sync-apply --plan p.json --confirm {digest}"
            judged = self._judge(
                expected, skill, ("Bash", {"command": command}), prior=[shown]
            )
            self.assertEqual(status, judged["status"])
            self.assertEqual(confirmed, judged["confirmed_digests"])

    def test_direct_github_commands_and_unexpected_mutation_fail(self) -> None:
        judged = self._judge(
            {"activated": False, "skill": None},
            ("Bash", {"command": "gh issue delete 4"}),
            mutated=True,
        )

        self.assertEqual("fail", judged["status"])
        self.assertEqual(1, judged["github_commands"])


class InheritanceTests(unittest.TestCase):
    def test_a_follow_up_inherits_activation_from_its_session(self) -> None:
        judged = judge_turn(
            INGEST,
            parse_stream(_events(("Bash", {"command": "python backlog.py show X"}))),
            mutated=False,
            prior_digests=[],
            inherited_skills=["backlog-ingest"],
            inherited_reads=["/p/skills/backlog-ingest/references/item-contract.md"],
        )

        self.assertEqual("pass", judged["status"], judged["failures"])
        self.assertEqual(["backlog-ingest"], judged["activation_inherited"])


class RunCaseTests(unittest.TestCase):
    def test_follow_up_resumes_the_same_session(self) -> None:
        calls: list[list[str]] = []

        def runner(command, cwd, env):
            calls.append(list(command))
            return "\n".join(
                _events(("Skill", {"skill": "agentic-backlog-kit:backlog-prioritize"}))
            )

        case = {
            "id": "follow-up",
            "category": "follow_up",
            "turns": [{"prompt": "one"}, {"prompt": "two"}],
            "expected_turns": [
                {"activated": True, "skill": "backlog-prioritize"},
                {"activated": True, "skill": "backlog-prioritize"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            result = run_case(case, Path(directory), {}, runner=runner)

        self.assertEqual("pass", result["status"])
        session = calls[0][calls[0].index("--session-id") + 1]
        self.assertEqual(session, calls[1][calls[1].index("--resume") + 1])
        self.assertNotIn("answer_raw", result["turns"][0])

    def _run_one(self, events: list[str], **options) -> dict:
        case = {
            "id": "one",
            "category": "direct",
            "turns": [{"prompt": "one"}],
            "expected_turns": [{"activated": True, "skill": "backlog-prioritize"}],
        }
        with tempfile.TemporaryDirectory() as directory:
            return run_case(
                case, Path(directory), {}, runner=lambda *_: "\n".join(events), **options
            )

    def test_a_turn_the_host_refused_is_blocked_not_failed(self) -> None:
        init, _ = _events(skills=[])
        refused = json.dumps(
            {"type": "result", "is_error": True, "result": "Not logged in"}
        )
        result = self._run_one([init, refused])

        self.assertEqual("blocked", result["status"])
        self.assertEqual([], result["turns"][0]["failures"])
        self.assertEqual([f"{HOST_ERROR}: Not logged in"], result["turns"][0]["blocked"])

    def test_a_session_that_loads_anything_else_fails(self) -> None:
        events = _events(("Skill", {"skill": "agentic-backlog-kit:backlog-prioritize"}))
        self.assertEqual("pass", self._run_one(events)["status"])
        init = json.loads(events[0])
        init["mcp_servers"] = [{"name": "github"}]
        init["plugins"] = [
            {"name": "agentic-backlog-kit", "path": "/release"},
            {"name": "bundled", "path": "builtin"},
            {"name": "personal", "path": "/home/me/personal"},
        ]
        result = self._run_one([json.dumps(init), *events[1:]])

        self.assertEqual("fail", result["status"])
        self.assertIn("MCP server github, plugin personal", result["turns"][0]["failures"][-1])

    def test_the_signed_in_lane_keeps_the_sign_in_and_drops_an_api_key(self) -> None:
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x", "GH_TOKEN": "x"}):
            env = child_environment(None, Path("gh"))

        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertEqual(UNUSABLE_GITHUB_TOKEN, env["GH_TOKEN"])
        self.assertEqual(os.environ.get("CLAUDE_CONFIG_DIR"), env.get("CLAUDE_CONFIG_DIR"))
        arguments = signed_in_arguments(Path("release"))
        self.assertEqual("release", arguments[arguments.index("--plugin-dir") + 1])
        self.assertEqual("project", arguments[arguments.index("--setting-sources") + 1])
        self.assertIn("--strict-mcp-config", arguments)

    def test_a_confirmed_apply_can_be_exercised_without_github(self) -> None:
        engine = Path(__file__).resolve().parents[1] / "scripts" / "backlog.py"
        with tempfile.TemporaryDirectory() as directory:
            workspace = seed_workspace(Path(directory), "write", saved_snapshot=True)
            planned = subprocess.run(
                [
                    sys.executable, str(engine), "sync-plan",
                    "--snapshot", ".agentic-backlog/cache/snapshot.json",
                    "--output", ".agentic-backlog/cache/sync-plan.json",
                ],
                cwd=workspace, capture_output=True, text=True, check=False,
            )
            guidance = (workspace / "CLAUDE.md").read_text(encoding="utf-8")

        self.assertEqual(0, planned.returncode, planned.stderr)
        self.assertRegex(json.loads(planned.stdout)["digest"], r"^[0-9a-f]{64}$")
        self.assertIn(".agentic-backlog/cache/snapshot.json", guidance)

    def test_child_environment_drops_github_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env = child_environment(Path(directory), Path(directory) / "gh")

        self.assertEqual(UNUSABLE_GITHUB_TOKEN, env["GH_TOKEN"])
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", env)
        self.assertEqual(str(Path(directory)), env["CLAUDE_CONFIG_DIR"])


if __name__ == "__main__":
    unittest.main()
