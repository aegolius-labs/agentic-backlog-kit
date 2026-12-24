"""Pin that a plan says when the Project will close an issue.

GitHub's "Auto-close issue" Project workflow closes an issue once its Status
becomes done. The kit does not ask for that closure, so before this check it
appeared in neither the plan nor the receipt.
"""

from __future__ import annotations

import unittest

from agentic_backlog_kit.github import GitHubApiError
from agentic_backlog_kit.manifest import ManifestError
from agentic_backlog_kit.snapshot import GitHubSnapshotReader
from agentic_backlog_kit.sync import (
    ApplyAuthorizationError,
    apply_plan,
    build_sync_plan,
    render_issue_body,
    sync_plan_from_dict,
)
from tests.helpers import item, manifest

ON = [{"name": "Auto-close issue", "enabled": True}]
OFF = [{"name": "Auto-close issue", "enabled": False}]
DONE = {"T-1": {"Status": "Done"}}


def _snapshot(data: dict, *, state: str = "open", in_project: bool = True, **extra) -> dict:
    return {
        "issues": [
            {
                "abk_id": "T-1",
                "number": 7,
                "title": data["items"][0]["title"],
                "body": render_issue_body(data["items"][0]),
                "type": "Task",
                "state": state,
                "in_project": in_project,
                "parent_abk_id": None,
                "depends_on_abk_ids": [],
                "project_fields": {"Status": "Ready"} if in_project else {},
            }
        ],
        **extra,
    }


class IssueClosureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = manifest(item("T-1"))

    def _closes(self, workflows, *, transitions=DONE, **snapshot) -> list[str]:
        remote = _snapshot(self.data, project_workflows=workflows, **snapshot)
        plan = build_sync_plan(self.data, remote, transitions=transitions)
        return [entry["closes"] for entry in plan.issue_closures]

    def test_a_move_to_done_is_reported_when_the_workflow_is_on(self) -> None:
        plan = build_sync_plan(
            self.data, _snapshot(self.data, project_workflows=ON), transitions=DONE
        )

        self.assertEqual(
            [
                {
                    "item_id": "T-1",
                    "issue_number": 7,
                    "status": "Done",
                    "closes": "expected",
                    "reason": "the Project's 'Auto-close issue' workflow is on",
                }
            ],
            plan.as_dict()["issue_closures"],
        )

    def test_a_setting_the_kit_cannot_read_is_reported_as_possible(self) -> None:
        self.assertEqual(["possible"], self._closes(None))
        plan = build_sync_plan(self.data, _snapshot(self.data), transitions=DONE)
        self.assertEqual("possible", plan.issue_closures[0]["closes"])

    def test_an_unrecognized_workflow_may_be_the_closing_one_renamed(self) -> None:
        self.assertEqual(["possible"], self._closes([{"name": "Tidy up", "enabled": True}]))
        self.assertEqual([], self._closes([{"name": "Tidy up", "enabled": False}]))

    def test_nothing_is_reported_when_nothing_will_close(self) -> None:
        self.assertEqual([], self._closes(OFF))
        self.assertEqual([], self._closes([{"name": "Item closed", "enabled": True}]))
        self.assertEqual([], self._closes(ON, state="closed"))
        self.assertEqual([], self._closes(ON, transitions={"T-1": {"Status": "Blocked"}}))
        self.assertEqual([], self._closes(ON, transitions=None))

    def test_an_item_added_as_done_is_reported_too(self) -> None:
        self.data["items"][0]["status"] = "Done"
        new = build_sync_plan(self.data, {"issues": [], "project_workflows": ON})
        self.assertEqual(
            [("T-1", None)],
            [(entry["item_id"], entry["issue_number"]) for entry in new.issue_closures],
        )
        self.assertEqual(["expected"], self._closes(ON, transitions=None, in_project=False))

    def test_the_digest_covers_the_warning_and_the_setting(self) -> None:
        plan = build_sync_plan(
            self.data, _snapshot(self.data, project_workflows=ON), transitions=DONE
        )
        saved = plan.as_dict()
        self.assertEqual(plan, sync_plan_from_dict(saved))
        with self.assertRaises(ManifestError):
            sync_plan_from_dict({**saved, "issue_closures": []})
        with self.assertRaises(ManifestError):
            sync_plan_from_dict({**saved, "issue_closures": "none"})
        with self.assertRaises(ApplyAuthorizationError):
            apply_plan(
                plan,
                executor=lambda action: self.fail("nothing may be written"),
                confirmation=plan.digest,
                manifest=self.data,
                remote_snapshot=_snapshot(self.data, project_workflows=OFF),
            )

    def test_the_receipt_repeats_what_the_plan_said(self) -> None:
        remote = _snapshot(self.data, project_workflows=ON)
        plan = build_sync_plan(self.data, remote, transitions=DONE)
        receipt = apply_plan(
            plan,
            executor=lambda action: None,
            confirmation=plan.digest,
            manifest=self.data,
            remote_snapshot=remote,
        )
        self.assertEqual(plan.issue_closures, receipt.issue_closures)


class WorkflowReadTests(unittest.TestCase):
    def _read(self, answer):
        class Transport:
            def rest(self, method, path, payload=None):
                return []

            def graphql(self, query, variables):
                if "query ProjectWorkflows" not in query:
                    return {
                        "owner": {
                            "projectV2": {
                                "items": {"nodes": [], "pageInfo": {"hasNextPage": False}}
                            }
                        }
                    }
                if isinstance(answer, Exception):
                    raise answer
                return answer

        return GitHubSnapshotReader(
            Transport(), owner="o", repository="r", project_number=1
        ).read()["project_workflows"]

    def test_an_unreadable_setting_does_not_stop_the_snapshot(self) -> None:
        self.assertIsNone(self._read(GitHubApiError(403, "not accessible")))
        self.assertIsNone(self._read({"owner": {"projectV2": {"workflows": None}}}))


if __name__ == "__main__":
    unittest.main()
