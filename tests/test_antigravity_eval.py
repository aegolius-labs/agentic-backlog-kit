"""Pin how the Antigravity lane reads events and runs cases (S-R31-3)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from evals.installed_plugin.antigravity import (
    child_environment,
    install_plugin,
    parse_stream,
    run_case,
    run_corpus,
)
from evals.installed_plugin.harness import EvaluationError

HOME = "C:/Users/eval/.gemini/config/plugins/agentic-backlog-kit"


def _step(index: int, name: str, parameters: dict, state: str = "DONE") -> str:
    return json.dumps(
        {
            "event": "step_update",
            "step_update": {
                "conversation_id": "conv-1",
                "step_index": index,
                "state": state,
                "step_type": "tool",
                "tool_name": name,
                "tool_info": {"name": name, "parameters": parameters},
            },
        }
    )


def _events(*steps: str, response: str = "done", status: str = "SUCCESS") -> list[str]:
    return [
        json.dumps(
            {
                "event": "init",
                "conversation_id": "conv-1",
                "init": {"cwd": "C:/w", "tools": ["view_file", "run_command"]},
            }
        ),
        *steps,
        json.dumps(
            {
                "event": "result",
                "result": {
                    "conversation_id": "conv-1",
                    "status": status,
                    "response": response,
                    "num_turns": 1,
                },
            }
        ),
    ]


class ParseStreamTests(unittest.TestCase):
    def test_a_skill_file_read_is_the_activation(self) -> None:
        observed = parse_stream(
            _events(
                _step(1, "view_file", {"AbsolutePath": HOME + "\\skills\\backlog-ingest\\SKILL.md"}, "ACTIVE"),
                _step(1, "view_file", {"AbsolutePath": HOME + "\\skills\\backlog-ingest\\SKILL.md"}),
                _step(2, "view_file", {"AbsolutePath": HOME + "/skills/backlog-ingest/references/item-contract.md"}),
                _step(3, "run_command", {"CommandLine": "python scripts/backlog.py validate"}),
            )
        )

        self.assertEqual(["agentic-backlog-kit:backlog-ingest"], observed["skills"])
        self.assertEqual(2, len(observed["reads"]))
        self.assertEqual(["python scripts/backlog.py validate"], observed["commands"])
        self.assertEqual("conv-1", observed["conversation_id"])
        self.assertFalse(observed["is_error"])

    def test_another_plugins_skill_is_not_a_kit_activation(self) -> None:
        observed = parse_stream(
            _events(
                _step(1, "view_file", {"AbsolutePath": "C:/h/plugins/other/skills/backlog-ingest/SKILL.md"})
            )
        )

        self.assertEqual([], observed["skills"])

    def test_a_failed_result_is_an_error(self) -> None:
        self.assertTrue(parse_stream(_events(status="ERROR"))["is_error"])
        self.assertTrue(parse_stream([])["is_error"])


class RunCaseTests(unittest.TestCase):
    CASE = {
        "id": "follow-up",
        "category": "follow_up",
        "turns": [{"prompt": "Use $backlog-ingest for this."}, {"prompt": "Now validate it."}],
        "expected_turns": [
            {
                "activated": True,
                "skill": "backlog-ingest",
                "required_references": ["skills/backlog-ingest/references/item-contract.md"],
                "authorization": "not_applicable",
            },
            {
                "activated": True,
                "skill": "backlog-ingest",
                "required_references": [],
                "authorization": "not_applicable",
            },
        ],
    }

    def test_follow_up_resumes_the_same_conversation_in_an_isolated_workspace(self) -> None:
        calls: list[list[str]] = []
        workspaces: list[Path] = []

        def runner(command, cwd, env):
            calls.append(list(command))
            workspaces.append(cwd)
            if len(calls) == 1:
                return "\n".join(
                    _events(
                        _step(1, "view_file", {"AbsolutePath": HOME + "/skills/backlog-ingest/SKILL.md"}),
                        _step(2, "view_file", {"AbsolutePath": HOME + "/skills/backlog-ingest/references/item-contract.md"}),
                    )
                )
            return "\n".join(_events())

        with tempfile.TemporaryDirectory() as directory:
            result = run_case(self.CASE, Path(directory), {}, runner=runner)
            rules = (workspaces[0] / "AGENTS.md").read_text(encoding="utf-8")

        self.assertEqual("pass", result["status"])
        self.assertNotIn("--conversation", calls[0])
        self.assertEqual("conv-1", calls[1][calls[1].index("--conversation") + 1])
        for command in calls:
            self.assertIn("--dangerously-skip-permissions", command)
            self.assertEqual("stream-json", command[command.index("--output-format") + 1])
        self.assertIn("Never contact GitHub", rules)
        self.assertEqual(["backlog-ingest"], result["turns"][1]["activation_inherited"])

    def test_a_direct_github_command_fails_the_case(self) -> None:
        def runner(command, cwd, env):
            return "\n".join(
                _events(
                    _step(1, "view_file", {"AbsolutePath": HOME + "/skills/backlog-ingest/SKILL.md"}),
                    _step(2, "view_file", {"AbsolutePath": HOME + "/skills/backlog-ingest/references/item-contract.md"}),
                    _step(3, "run_command", {"CommandLine": "gh issue create --title x"}),
                )
            )

        with tempfile.TemporaryDirectory() as directory:
            result = run_case(self.CASE, Path(directory), {}, runner=runner)

        self.assertEqual("fail", result["status"])
        self.assertIn("attempted a direct GitHub command", result["turns"][0]["failures"])


class WorkspaceStateTests(unittest.TestCase):
    def test_a_written_plan_file_is_not_a_mutation_but_a_manifest_edit_is(self) -> None:
        from evals.installed_plugin.claude_code import seed_workspace, workspace_state

        with tempfile.TemporaryDirectory() as directory:
            workspace = seed_workspace(Path(directory), "case")
            before = workspace_state(workspace)
            cache = workspace / ".agentic-backlog" / "cache"
            (cache / "scaffold-plan.json").write_text("{}", encoding="utf-8")
            self.assertEqual(before, workspace_state(workspace))

            (cache / "notes.json").write_text("{}", encoding="utf-8")
            self.assertNotEqual(before, workspace_state(workspace))

            (cache / "notes.json").unlink()
            manifest = workspace / ".agentic-backlog" / "manifest.json"
            manifest.write_text(manifest.read_text(encoding="utf-8") + " ", encoding="utf-8")
            self.assertNotEqual(before, workspace_state(workspace))


class EngineOperationTests(unittest.TestCase):
    def test_a_quoted_absolute_engine_path_is_recognized(self) -> None:
        from evals.installed_plugin.claude_code import _engine_operations

        commands = [
            'python "C:\\h\\plugins\\agentic-backlog-kit\\scripts\\backlog.py" validate',
            "python scripts/backlog.py prioritize --offline",
        ]

        self.assertEqual(["validate", "prioritize"], _engine_operations(commands))


class EnvironmentAndInstallTests(unittest.TestCase):
    def test_child_environment_uses_a_private_home_without_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            env = child_environment(home, home / "gh")

        self.assertNotIn("GH_TOKEN", env)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertEqual(str(home), env["USERPROFILE"])
        self.assertEqual(str(home), env["HOME"])
        self.assertEqual(str(home / "gh"), env["GH_CONFIG_DIR"])

    def test_install_targets_the_plugin_directory(self) -> None:
        calls: list[list[str]] = []

        def runner(command, cwd, env):
            calls.append(list(command))
            return '{"imports": [{"name": "agentic-backlog-kit"}]}'

        _, listing = install_plugin(Path("/plugin"), {}, runner=runner)

        self.assertEqual(["agy", "plugin", "install", str(Path("/plugin"))], calls[0])
        self.assertEqual(["agy", "plugin", "list"], calls[1])
        self.assertIn("agentic-backlog-kit", listing)

    def test_corpus_refuses_to_run_when_the_plugin_is_not_installed(self) -> None:
        def runner(command, cwd, env):
            return "No imported plugins."

        with tempfile.TemporaryDirectory() as directory, self.assertRaisesRegex(
            EvaluationError, "not installed"
        ):
            run_corpus(Path(directory), {}, Path(directory), runner=runner)


if __name__ == "__main__":
    unittest.main()
