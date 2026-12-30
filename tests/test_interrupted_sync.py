"""A sync that stops anywhere must be finished by the next one.

Found by a QA session on 2026-12-24: a write that failed after the card was
added, but before its Status, left the card in "No Status" for good while every
later sync reported convergence.
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from agentic_backlog_kit.api_benchmark import SimulatedGitHub
from agentic_backlog_kit.cli import main
from agentic_backlog_kit.github import GitHubApiError, GitHubPlanExecutor, GitHubService
from agentic_backlog_kit.manifest import ManifestError, load_manifest, validate_manifest
from agentic_backlog_kit.mutations import add_item, file_sha256, save_manifest
from agentic_backlog_kit.snapshot import GitHubSnapshotReader
from agentic_backlog_kit.sync import apply_plan, build_sync_plan

from tests.helpers import is_membership_query, item, manifest, membership_data


TARGET = {"owner": "aegolius-labs", "repository": "example", "project_number": 1}


class FailingGitHub(SimulatedGitHub):
    """Fails write number ``fail_at``, before or after GitHub carried it out."""

    fail_at = 0
    answer_lost = False
    writes = 0

    def _write(self, send: Callable[[], Any]) -> Any:
        self.writes += 1
        if self.writes != self.fail_at:
            return send()
        if self.answer_lost:
            send()
        raise GitHubApiError(0, "connection dropped")

    def rest(self, method: str, path: str, payload: Any = None) -> Any:
        def send() -> Any:
            return super(FailingGitHub, self).rest(method, path, payload)

        return send() if method == "GET" else self._write(send)

    def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if is_membership_query(query):
            return membership_data(variables)

        def send() -> dict[str, Any]:
            return super(FailingGitHub, self).graphql(query, variables)

        return self._write(send) if "mutation" in query else send()

    def state(self) -> dict[str, Any]:
        return {
            "issues": sorted((i["title"], i["state"], i["body"]) for i in self.issues),
            "parents": dict(sorted(self._titles(self.parents.items()))),
            "blocked_by": {k: sorted(v) for k, v in self.blocked_by.items() if v},
            "cards": sorted(
                (card["number"], json.dumps(card["fields"], sort_keys=True))
                for card in self.project_items
            ),
        }

    def _titles(self, pairs: Any) -> Any:
        return ((self._issue(a)["title"], self._issue(b)["title"]) for a, b in pairs)


def read(github: SimulatedGitHub) -> dict[str, Any]:
    return GitHubSnapshotReader(github, **TARGET).read()


def sync(github: SimulatedGitHub, data: dict[str, Any]) -> list[str]:
    snapshot = read(github)
    plan = build_sync_plan(data, snapshot)
    apply_plan(
        plan,
        executor=GitHubPlanExecutor(
            GitHubService(github, **TARGET), remote_snapshot=snapshot
        ),
        confirmation=plan.digest,
        manifest=data,
        remote_snapshot=snapshot,
    )
    return [action.kind for action in plan.actions]


def backlog() -> dict[str, Any]:
    return validate_manifest(
        manifest(
            item("F", item_type="Feature"),
            item("S1", item_type="Story", parent="F", sprint="Sprint 1"),
            item("S2", item_type="Story", parent="F", depends_on=["S1"]),
        )
    )


class InterruptedSyncTests(unittest.TestCase):
    def test_the_next_sync_finishes_whatever_an_interrupted_one_left(self) -> None:
        data = backlog()
        clean = FailingGitHub(data)
        sync(clean, data)
        self.assertGreater(clean.writes, 20)

        for answer_lost in (False, True):
            for fail_at in range(1, clean.writes + 1):
                with self.subTest(fail_at=fail_at, answer_lost=answer_lost):
                    github = FailingGitHub(data)
                    github.fail_at, github.answer_lost = fail_at, answer_lost
                    with self.assertRaises(Exception):
                        sync(github, data)
                    sync(github, data)
                    self.assertEqual(github.state(), clean.state())
                    self.assertEqual(sync(github, data), [])

    def test_a_card_without_status_gets_the_manifests(self) -> None:
        data = backlog()
        github = FailingGitHub(data)
        sync(github, data)
        del github.project_items[2]["fields"]["Status"]
        plan = build_sync_plan(data, read(github))
        self.assertEqual(
            [(a.kind, a.item_id, a.payload) for a in plan.actions],
            [("project.set_fields", "S2", {"fields": {"Status": "Ready"}})],
        )
        self.assertFalse(plan.as_dict()["priority_only"])

    def test_a_closed_issue_without_status_is_not_reopened_by_one(self) -> None:
        data = backlog()
        github = FailingGitHub(data)
        sync(github, data)
        del github.project_items[2]["fields"]["Status"]
        github.issues[2]["state"] = "closed"
        self.assertEqual(build_sync_plan(data, read(github)).actions, [])

    def test_filling_in_a_done_status_warns_about_the_closure(self) -> None:
        data = backlog()
        github = FailingGitHub(data)
        sync(github, data)
        del github.project_items[2]["fields"]["Status"]
        data["items"][2]["status"] = "Done"
        closures = build_sync_plan(data, read(github)).issue_closures
        self.assertEqual([entry["item_id"] for entry in closures], ["S2"])


class CopiedMarkerTests(unittest.TestCase):
    def test_a_duplicated_issue_is_named_with_the_way_out(self) -> None:
        data = backlog()
        github = FailingGitHub(data)
        sync(github, data)
        copied = copy.deepcopy(github.issues[1])
        copied.update(id=100_004, node_id="ISSUE_4", number=4)
        github.issues.append(copied)
        with self.assertRaises(ManifestError) as caught:
            build_sync_plan(data, read(github))
        for part in ("#2", "#4", "Duplicate issue", "agentic-backlog-kit:id=S1"):
            self.assertIn(part, str(caught.exception))

    def test_text_pasted_from_a_managed_issue_converges(self) -> None:
        pasted = "<!-- agentic-backlog-kit:written=v1;title=00;body=00 -->"
        for field, value in (("description", pasted), ("acceptance_criteria", [pasted])):
            with self.subTest(field=field):
                draft = item("X", item_type="Feature")
                draft[field] = value
                data = validate_manifest(manifest(draft))
                github = FailingGitHub(data)
                sync(github, data)
                self.assertEqual(sync(github, data), [])


class GitHubLimitTests(unittest.TestCase):
    def test_text_github_would_refuse_never_reaches_a_plan(self) -> None:
        for field, length in (("title", 257), ("description", 65_536)):
            with self.subTest(field=field):
                draft = item("X", item_type="Feature")
                draft[field] = "x" * length
                with self.assertRaisesRegex(ManifestError, "GitHub accepts at most"):
                    build_sync_plan(validate_manifest(manifest(draft)), {"issues": []})


class AdoptionTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.manifest = Path(temporary.name) / "manifest.json"
        self.plan = Path(temporary.name) / "plan.json"
        data = manifest(item("A"))
        self.manifest.write_text(json.dumps(data), encoding="utf-8")
        self.github = FailingGitHub(data)
        for number in (1, 2):
            self.github.rest(
                "POST",
                "/repos/aegolius-labs/example/issues",
                {"title": f"Existing {number}", "body": "text"},
            )

    def run_cli(self, *arguments: str) -> dict[str, Any]:
        output = StringIO()
        with patch("agentic_backlog_kit.cli._transport", return_value=self.github):
            with redirect_stdout(output), patch("sys.stderr", output):
                main([*arguments, "--manifest", str(self.manifest)])
        return json.loads(output.getvalue())

    def adopt(self) -> dict[str, Any]:
        digest = self.run_cli("import-plan", "--output", str(self.plan))["digest"]
        receipt = str(self.plan.with_name("receipt.json"))
        return self.run_cli(
            "import-apply", "--plan", str(self.plan),
            "--confirm", digest, "--receipt", receipt,
        )  # fmt: skip

    def ids(self) -> list[str]:
        return [entry["id"] for entry in load_manifest(self.manifest)["items"]]

    def test_an_item_added_during_adoption_is_kept(self) -> None:
        self.github.capabilities = _all_capabilities()
        update = self.github.rest

        def rest(method: str, path: str, payload: Any = None) -> Any:
            if method == "PATCH" and "B" not in self.ids():
                before = file_sha256(self.manifest)
                merged, _ = add_item(load_manifest(self.manifest), item("B"))
                save_manifest(self.manifest, merged, expected_sha256=before)
            return update(method, path, payload)

        self.github.rest = rest  # type: ignore[method-assign]
        self.adopt()
        self.assertEqual(self.ids(), ["A", "B", "GH-1", "GH-2"])

    def test_the_summary_says_which_issues_will_look_different(self) -> None:
        self.github.capabilities = _all_capabilities()
        self.adopt()

        def summary(*flags: str) -> dict[str, Any]:
            return self.run_cli("sync-plan", "--output", str(self.plan), *flags)

        kept = summary("--preserve-body")
        first = summary()

        self.assertEqual([], kept["first_body_rewrites"])
        self.assertEqual(["GH-1", "GH-2"], first["first_body_rewrites"])
        self.assertEqual(1, first["action_kinds"]["issue.create"])
        self.assertEqual(first["actions"], sum(first["action_kinds"].values()))

        self.run_cli(
            "sync-apply", "--plan", str(self.plan), "--confirm", first["digest"],
            "--receipt", str(self.plan.with_name("sync.json")),
        )  # fmt: skip
        self.assertEqual([], summary()["first_body_rewrites"])

    def test_an_interrupted_adoption_names_its_repair(self) -> None:
        self.github.capabilities = _all_capabilities()
        self.github.fail_at = self.github.writes + 2
        failure = self.adopt()
        self.assertEqual(failure["applied_actions"], 1)
        self.assertIn("import-reconcile", failure["hint"])
        self.assertEqual(self.run_cli("import-reconcile")["recovered"], ["GH-1"])


def _all_capabilities() -> frozenset[str]:
    from agentic_backlog_kit.capabilities import ALL_CAPABILITIES

    return ALL_CAPABILITIES


class SprintGuidanceTests(unittest.TestCase):
    def test_the_sprint_skill_moves_tracked_items_with_transitions(self) -> None:
        """A manifest patch alone plans nothing, so the skill must not rely on it."""

        data = backlog()
        github = FailingGitHub(data)
        sync(github, data)
        data["items"][2].update(sprint="Sprint 1", status="Planned")
        snapshot = read(github)
        self.assertEqual(build_sync_plan(data, snapshot).actions, [])
        moved = build_sync_plan(
            data, snapshot, transitions={"S2": {"Sprint": "Sprint 1", "Status": "Planned"}}
        )
        self.assertEqual([a.kind for a in moved.actions], ["project.transition"])

        skills = Path(__file__).resolve().parents[1] / "skills"
        for name in ("backlog-sprint-plan", "backlog-sync-github"):
            text = (skills / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("--transition-sprint", text)


if __name__ == "__main__":
    unittest.main()
