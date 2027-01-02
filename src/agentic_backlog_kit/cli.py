from __future__ import annotations

import argparse
import json
import os
import sys
import shutil
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Sequence

from .bootstrap import (
    BootstrapAuthorizationError,
    BootstrapExecutor,
    apply_bootstrap_plan,
    bootstrap_plan_from_dict,
    build_bootstrap_plan,
)
from .capabilities import (
    ACTION_CAPABILITIES,
    CapabilityError,
    inspect_route,
    require_capabilities,
)
from .evidence import observed_state
from .execution import failure_hint, read_failure_hint
from .freshness import (
    DEFAULT_CACHE_PATH,
    DEFAULT_MAX_AGE_SECONDS,
    FreshnessError,
    closed_issues_not_done,
    invalidate_cache,
    manifest_behind,
    resolve_snapshot,
    try_write_cache,
    utc_now_iso,
)
from .importing import (
    ImportExecutor,
    apply_import_plan,
    build_import_plan,
    find_orphans,
    import_plan_from_dict,
    merge_imported_items,
    reconcile_orphans,
)
from .github import (
    GitHubAccessError,
    GitHubApiError,
    GitHubCliTransport,
    GitHubHttpTransport,
    GitHubPlanExecutor,
    GitHubScaffoldExecutor,
    GitHubService,
)
from .manifest import (
    ManifestError,
    default_manifest,
    load_manifest,
    read_json_file,
)
from . import usage
from .usage import UsageError, record_event
from .iterations import (
    IterationAuthorizationError,
    apply_iteration_plan,
    build_iteration_plan,
    iteration_plan_from_dict,
    verify_iteration_apply,
)
from .mutations import (
    StaleManifestError,
    add_item,
    file_sha256,
    save_manifest,
    update_item,
)
from .onboarding import (
    ignore_generated_files,
    repository_from_remote,
    require_repository_access,
)
from .naming import ReceiptFile, name_plan, plan_name
from .priority import explain_next, prioritize, select_next
from .schedule import (
    DEFAULT_DAYS_PER_EFFORT,
    build_schedule,
    render_markdown,
    render_mermaid,
)
from .scaffold import (
    ScaffoldAuthorizationError,
    apply_scaffold_plan,
    build_scaffold_plan,
    scaffold_plan_from_dict,
)
from .snapshot import (
    GitHubProjectDiscoveryReader,
    GitHubScaffoldSnapshotReader,
    GitHubSnapshotReader,
)
from .sprint import plan_sprint, sprint_plan_payload
from .verification import DEFAULT_VERIFY_WINDOW, verify_sync_apply
from .sync import (
    ApplyAuthorizationError,
    apply_plan,
    build_sync_plan,
    first_body_rewrites,
    compose_operational_state,
    sync_plan_from_dict,
)


DEFAULT_MANIFEST = ".agentic-backlog/manifest.json"
NAME_HELP = (
    "Unique human-readable name for this plan and its receipt, such as "
    "'add-login-stories' (default: named from the date and the plan's content). "
    "A label only: apply is still confirmed by digest"
)
RECEIPT_HELP = (
    "Write the receipt to this new path (default: "
    ".agentic-backlog/receipts/PLAN-NAME.json). An existing receipt is never "
    "overwritten"
)


def _write_json(path: Path, data: dict[str, Any], *, force: bool = True) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite: {path} already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def _print_json(data: Any) -> None:
    # A Windows pipe uses a legacy code page that cannot hold every title. Its
    # readers get escaped JSON, which means the same and survives any encoding.
    encoding = (getattr(sys.stdout, "encoding", None) or "utf-8").lower()
    unicode_safe = encoding.replace("_", "-") in {"utf-8", "utf8"}
    print(json.dumps(data, indent=2, ensure_ascii=not unicode_safe))


def _receipt_summary(receipt: Any) -> dict[str, Any]:
    """The receipt with its journal counted by kind.

    The receipt file keeps every action in full. Printing them again puts each
    issue body into the context of the agent that ran the command.
    """

    summary = asdict(receipt)
    kinds = Counter(action["kind"] for action in summary.pop("completed_actions"))
    summary["completed_by_kind"] = dict(sorted(kinds.items()))
    return summary


def _print_text(text: str) -> None:
    """Print text for a person; UTF-8 when the stream's own encoding can't hold it."""

    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
    print(text)


def _count(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def _require_bare_repository(owner: str, repository: str) -> None:
    if "/" in owner or "/" in repository:
        raise ManifestError(
            "--owner and --repository are separate names: for github.com/acme/app "
            "pass --owner acme --repository app"
        )


def _transport(backend: str):
    gh_path = shutil.which("gh")
    if backend == "gh" or (backend == "auto" and gh_path):
        if not gh_path:
            raise GitHubAccessError(
                "GitHub CLI backend requested but 'gh' is not installed"
            )
        return GitHubCliTransport(gh_path)
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise GitHubAccessError(
            "Direct GitHub API access requires GH_TOKEN or GITHUB_TOKEN; "
            "alternatively install and authenticate GitHub CLI"
        )
    return GitHubHttpTransport(token)


def _read_snapshot(path: str | None, manifest: dict[str, Any], backend: str) -> dict[str, Any]:
    if path:
        return read_json_file(path, "Snapshot file")
    github = manifest["github"]
    return GitHubSnapshotReader(
        _transport(backend),
        owner=github["owner"],
        repository=github["repository"],
        project_number=github["project_number"],
    ).read()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="abk",
        description="Deterministic GitHub backlog planning and reconciliation",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="Create a compact local manifest")
    init.add_argument("--manifest", default=DEFAULT_MANIFEST)
    init.add_argument("--owner", required=True)
    init.add_argument("--repository", required=True)
    init.add_argument("--project-number", type=int, required=True)
    init.add_argument("--force", action="store_true")

    init_plan = commands.add_parser(
        "init-plan", help="Discover or preview creation of the owner's Project"
    )
    init_plan.add_argument(
        "--owner",
        help="organization or user that owns the repository (default: from the "
        "clone's origin remote)",
    )
    init_plan.add_argument(
        "--repository",
        help="repository name, without the owner (default: from the clone's "
        "origin remote)",
    )
    init_plan.add_argument("--project-title", help="select or create this Project title")
    init_plan.add_argument(
        "--project-number", type=int, help="select this existing Project number"
    )
    init_plan.add_argument(
        "--snapshot", help="plan from a saved discovery snapshot instead of GitHub"
    )
    init_plan.add_argument("--output", help="write the plan here and print a summary")
    init_plan.add_argument("--name", help=NAME_HELP)
    init_plan.add_argument("--backend", choices=("auto", "gh", "api"), default="auto")

    init_apply = commands.add_parser(
        "init-apply", help="Apply one reviewed bootstrap plan and create the manifest"
    )
    init_apply.add_argument("--manifest", default=DEFAULT_MANIFEST)
    init_apply.add_argument("--plan", required=True)
    init_apply.add_argument("--confirm", required=True)
    init_apply.add_argument("--scaffold-plan")
    init_apply.add_argument("--receipt", help=RECEIPT_HELP)
    init_apply.add_argument("--force", action="store_true")
    init_apply.add_argument("--backend", choices=("auto", "gh", "api"), default="auto")

    capabilities = commands.add_parser(
        "capabilities", help="Report what the selected route can and cannot do"
    )
    capabilities.add_argument("--manifest", default=DEFAULT_MANIFEST)
    capabilities.add_argument(
        "--backend", choices=("auto", "gh", "api"), default="auto"
    )

    validate = commands.add_parser("validate", help="Validate without mutation")
    validate.add_argument("--manifest", default=DEFAULT_MANIFEST)

    priority = commands.add_parser("prioritize", help="Compute concise priority order")
    priority.add_argument("--manifest", default=DEFAULT_MANIFEST)
    priority.add_argument("--limit", type=_count, default=20)
    priority.add_argument(
        "--include-completed",
        action="store_true",
        help=(
            "Include completed work. Completed items score zero and are "
            "released first so they never hold back their dependents, so they "
            "are omitted by default to keep the ranked head actionable."
        ),
    )
    _add_operational_arguments(priority)

    next_item = commands.add_parser("next", help="Return the next executable item")
    next_item.add_argument("--manifest", default=DEFAULT_MANIFEST)
    next_item.add_argument(
        "--explain",
        type=int,
        default=5,
        metavar="COUNT",
        help=(
            "Report up to this many higher-ranked items that were not selected, "
            "each with the reason. Pass 0 to report only the selection."
        ),
    )
    _add_operational_arguments(next_item)

    sprint = commands.add_parser("sprint-plan", help="Plan a dependency-safe sprint")
    sprint.add_argument("--manifest", default=DEFAULT_MANIFEST)
    sprint.add_argument("--capacity", type=int)
    sprint.add_argument("--sprint")
    sprint.add_argument("--snapshot", help="Fresh Project scaffold snapshot for target validation")
    sprint.add_argument(
        "--carryover",
        action="append",
        metavar="ID",
        help=(
            "Explicitly carry one item over from the sprint it is committed to. "
            "Replanning never moves committed work on its own; repeat per item."
        ),
    )
    _add_operational_arguments(sprint)
    sprint.add_argument("--as-of", help="ISO date used to resolve @current and @next")
    sprint.add_argument(
        "--skipped-limit",
        type=int,
        help="Project the skipped-item reasons to this many entries",
    )

    gantt = commands.add_parser(
        "gantt", help="Project the backlog onto a timeline and render a Gantt chart"
    )
    gantt.add_argument("--manifest", default=DEFAULT_MANIFEST)
    gantt.add_argument("--output")
    gantt.add_argument(
        "--format",
        choices=("markdown", "mermaid", "json"),
        default="markdown",
        help="markdown renders the chart with its basis and its limits stated",
    )
    gantt.add_argument(
        "--start",
        help=(
            "ISO date for day zero; defaults to workflow.iteration.start_date "
            "when the manifest declares one"
        ),
    )
    gantt.add_argument(
        "--days-per-effort",
        type=int,
        default=DEFAULT_DAYS_PER_EFFORT,
        help="Calendar days one effort point represents",
    )
    gantt.add_argument(
        "--lanes",
        type=int,
        default=1,
        help="How many items may run at once; one lane is a single worker",
    )
    gantt.add_argument(
        "--include-completed",
        action="store_true",
        help="Draw bars for completed work, which has no remaining duration",
    )
    gantt.add_argument("--title", default="Backlog projection")
    _add_operational_arguments(gantt)

    show = commands.add_parser("show", help="Return one compact backlog item")
    show.add_argument("item_id")
    show.add_argument("--manifest", default=DEFAULT_MANIFEST)

    summary = commands.add_parser("summary", help="Return compact backlog counts")
    summary.add_argument("--manifest", default=DEFAULT_MANIFEST)
    for reader in (show, summary):
        reader.add_argument(
            "--observed",
            action="store_true",
            help=(
                "Read Status and Sprint from GitHub, through the same cache as "
                "`next`, instead of from the manifest"
            ),
        )
        reader.add_argument(
            "--backend", choices=("auto", "gh", "api"), default="auto"
        )

    item_add = commands.add_parser("item-add", help="Validate and add one item")
    item_add.add_argument("--manifest", default=DEFAULT_MANIFEST)
    item_add.add_argument("--input", required=True)

    item_update = commands.add_parser("item-update", help="Validate and patch one item")
    item_update.add_argument("item_id")
    item_update.add_argument("--manifest", default=DEFAULT_MANIFEST)
    item_update.add_argument("--input", required=True)

    snapshot = commands.add_parser("snapshot", help="Read managed state from GitHub")
    snapshot.add_argument("--manifest", default=DEFAULT_MANIFEST)
    snapshot.add_argument("--output")
    snapshot.add_argument("--backend", choices=("auto", "gh", "api"), default="auto")

    observe = commands.add_parser(
        "observe",
        help="Export observed GitHub state as evidence for a downstream system",
    )
    observe.add_argument("--manifest", default=DEFAULT_MANIFEST)
    observe.add_argument("--output")
    observe.add_argument(
        "--offline-snapshot",
        help="Use this exact snapshot file instead of the auto-refreshed cache",
    )
    observe.add_argument("--backend", choices=("auto", "gh", "api"), default="auto")
    observe.add_argument(
        "--max-age",
        type=int,
        default=DEFAULT_MAX_AGE_SECONDS,
        metavar="SECONDS",
        help=(
            "Treat the observed-state cache as fresh for this many seconds "
            f"before refetching (default {DEFAULT_MAX_AGE_SECONDS})"
        ),
    )

    import_plan = commands.add_parser(
        "import-plan", help="Preview adopting issues the repository already has"
    )
    import_plan.add_argument("--manifest", default=DEFAULT_MANIFEST)
    import_plan.add_argument("--snapshot", help="Unmanaged issue listing to reuse")
    import_plan.add_argument("--output")
    import_plan.add_argument("--backend", choices=("auto", "gh", "api"), default="auto")
    import_plan.add_argument(
        "--include",
        action="append",
        type=int,
        metavar="NUMBER",
        help="Adopt only these issue numbers; repeat per issue",
    )
    import_plan.add_argument("--name", help=NAME_HELP)
    import_plan.add_argument(
        "--limit", type=int, help="Adopt at most this many issues"
    )
    import_plan.add_argument(
        "--allow-duplicate-titles",
        action="store_true",
        help="Adopt an issue whose title already exists in the manifest",
    )
    import_plan.add_argument(
        "--infer-relationships",
        action="store_true",
        help=(
            "Propose the sub-issue parent and blocked-by dependencies GitHub "
            "already records; costs one extra batched read per 50 unmanaged issues"
        ),
    )

    import_reconcile = commands.add_parser(
        "import-reconcile",
        help="Record marked issues the manifest lost, without touching GitHub",
    )
    import_reconcile.add_argument("--manifest", default=DEFAULT_MANIFEST)
    import_reconcile.add_argument(
        "--backend", choices=("auto", "gh", "api"), default="auto"
    )
    import_reconcile.add_argument(
        "--infer-relationships",
        action="store_true",
        help=(
            "Recover the sub-issue parent and blocked-by dependencies GitHub "
            "records for each orphan; costs one extra batched read per 50 marked issues"
        ),
    )

    import_apply = commands.add_parser(
        "import-apply", help="Adopt one exact reviewed import plan"
    )
    import_apply.add_argument("--manifest", default=DEFAULT_MANIFEST)
    import_apply.add_argument("--plan", required=True)
    import_apply.add_argument("--confirm", required=True)
    import_apply.add_argument("--receipt", help=RECEIPT_HELP)
    import_apply.add_argument(
        "--backend", choices=("auto", "gh", "api"), default="auto"
    )

    sync_plan = commands.add_parser("sync-plan", help="Preview GitHub changes")
    sync_plan.add_argument("--manifest", default=DEFAULT_MANIFEST)
    sync_plan.add_argument("--snapshot")
    sync_plan.add_argument("--output")
    sync_plan.add_argument("--name", help=NAME_HELP)
    sync_plan.add_argument("--backend", choices=("auto", "gh", "api"), default="auto")
    sync_plan.add_argument("--preserve-body", action="store_true")
    sync_plan.add_argument(
        "--transition",
        action="append",
        metavar="ID=STATUS",
        help=(
            "Explicitly move one item's Status. Ordinary synchronization never "
            "rewrites Status for work GitHub already tracks; repeat per item."
        ),
    )
    sync_plan.add_argument(
        "--transition-sprint",
        action="append",
        metavar="ID=SPRINT",
        help="Explicitly move one item's iteration to an exact active title",
    )
    sync_plan.add_argument(
        "--overwrite-remote-edit",
        action="append",
        dest="overwrite_remote_edit",
        metavar="ITEM_ID",
        help=(
            "Plan the manifest's title/body for an item whose GitHub edit is "
            "being held, restoring the manifest's version; repeat per item. "
            "Rejected if the item is unknown or not currently held."
        ),
    )

    sync_apply = commands.add_parser(
        "sync-apply", help="Apply one exact reviewed plan"
    )
    sync_apply.add_argument("--manifest", default=DEFAULT_MANIFEST)
    sync_apply.add_argument("--plan", required=True)
    sync_apply.add_argument(
        "--confirm",
        help=(
            "Exact digest of the reviewed plan. Optional only for a plan made "
            "solely of Priority field updates, which is pre-authorized"
        ),
    )
    sync_apply.add_argument("--receipt", help=RECEIPT_HELP)
    sync_apply.add_argument("--backend", choices=("auto", "gh", "api"), default="auto")
    sync_apply.add_argument(
        "--verify-window",
        type=float,
        default=DEFAULT_VERIFY_WINDOW,
        help=(
            "Seconds to keep re-reading residuals that repeat just-applied writes "
            "before calling them drift (0 reads once)"
        ),
    )

    scaffold_snapshot = commands.add_parser(
        "scaffold-snapshot", help="Read GitHub Project fields, views, and labels"
    )
    scaffold_snapshot.add_argument("--manifest", default=DEFAULT_MANIFEST)
    scaffold_snapshot.add_argument("--output")
    scaffold_snapshot.add_argument(
        "--backend", choices=("auto", "gh", "api"), default="auto"
    )

    scaffold_plan = commands.add_parser(
        "scaffold-plan", help="Preview fields, labels, and Agile views"
    )
    scaffold_plan.add_argument("--manifest", default=DEFAULT_MANIFEST)
    scaffold_plan.add_argument("--snapshot")
    scaffold_plan.add_argument("--output")
    scaffold_plan.add_argument("--name", help=NAME_HELP)
    scaffold_plan.add_argument(
        "--backend", choices=("auto", "gh", "api"), default="auto"
    )

    scaffold_apply = commands.add_parser(
        "scaffold-apply", help="Apply one exact reviewed scaffold plan"
    )
    scaffold_apply.add_argument("--manifest", default=DEFAULT_MANIFEST)
    scaffold_apply.add_argument("--plan", required=True)
    scaffold_apply.add_argument("--confirm", required=True)
    scaffold_apply.add_argument("--receipt", help=RECEIPT_HELP)
    scaffold_apply.add_argument(
        "--backend", choices=("auto", "gh", "api"), default="auto"
    )

    iteration_plan = commands.add_parser(
        "iteration-plan", help="Resolve or preview a safe Project iteration lifecycle update"
    )
    iteration_plan.add_argument("--manifest", default=DEFAULT_MANIFEST)
    iteration_plan.add_argument("--target", required=True)
    iteration_plan.add_argument("--as-of")
    iteration_plan.add_argument("--snapshot")
    iteration_plan.add_argument("--output")
    iteration_plan.add_argument("--name", help=NAME_HELP)
    iteration_plan.add_argument(
        "--backend", choices=("auto", "gh", "api"), default="auto"
    )

    iteration_apply = commands.add_parser(
        "iteration-apply", help="Apply one exact reviewed iteration lifecycle plan"
    )
    iteration_apply.add_argument("--manifest", default=DEFAULT_MANIFEST)
    iteration_apply.add_argument("--plan", required=True)
    iteration_apply.add_argument("--confirm", required=True)
    iteration_apply.add_argument("--receipt", help=RECEIPT_HELP)
    iteration_apply.add_argument(
        "--backend", choices=("auto", "gh", "api"), default="auto"
    )
    usage = commands.add_parser(
        "usage",
        help="Opt-in usage evidence for this project (off unless enabled)",
    )
    usage_commands = usage.add_subparsers(dest="usage_command", required=True)
    usage_commands.add_parser("enable", help="Opt this project in to usage recording")
    usage_commands.add_parser("disable", help="Stop recording; keeps what exists")
    usage_commands.add_parser("purge", help="Delete this project's usage folder")
    usage_feedback = usage_commands.add_parser(
        "feedback", help="Append one validated feedback note"
    )
    usage_feedback.add_argument(
        "--verdict", required=True, choices=("helped", "neutral", "got_in_the_way")
    )
    usage_feedback.add_argument(
        "--source", required=True, choices=("agent-judgment", "person")
    )
    usage_feedback.add_argument(
        "--friction",
        action="append",
        default=[],
        help="One short friction phrase, never project data; repeat up to 5 times",
    )
    usage_feedback.add_argument("--run-id")
    usage_report = usage_commands.add_parser(
        "report", help="Read-only summary over one or more projects"
    )
    usage_report.add_argument(
        "--root", action="append", help="Project folder; repeat for several"
    )
    usage_report.add_argument(
        "--share",
        action="store_true",
        help="Print the summary as Markdown for a person to post",
    )
    usage_publish = usage_commands.add_parser(
        "publish",
        help="Post the summary to the repository the owner authorized in config",
    )
    usage_publish.add_argument(
        "--backend", choices=("auto", "gh", "api"), default="auto"
    )
    return parser


def _add_operational_arguments(parser: argparse.ArgumentParser) -> None:
    """Let a planning command read Status and Sprint from GitHub's current state.

    Fresh by default, offline explicit (owner decision D1, R35): without
    `--offline` or `--operational-snapshot`, planning auto-refreshes a small
    on-disk cache of observed state rather than falling back to local intent.
    """

    parser.add_argument(
        "--operational-snapshot",
        help=(
            "Exact remote sync snapshot supplying fresh Status and Sprint, used "
            "as given instead of the auto-refreshed cache."
        ),
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help=(
            "Use local intent only; never read or refresh the observed-state "
            "cache. A preview, not an answer: work finished on the board still "
            "looks open. Conflicts with --operational-snapshot."
        ),
    )
    parser.add_argument(
        "--max-age",
        type=int,
        default=DEFAULT_MAX_AGE_SECONDS,
        metavar="SECONDS",
        help=(
            "Treat the observed-state cache as fresh for this many seconds "
            f"before refetching (default {DEFAULT_MAX_AGE_SECONDS})"
        ),
    )
    parser.add_argument(
        "--report-operational-drift",
        action="store_true",
        help="Include the observed local/remote operational differences",
    )
    if not any("--backend" in action.option_strings for action in parser._actions):
        parser.add_argument(
            "--backend", choices=("auto", "gh", "api"), default="auto"
        )


def _cache_path(args: argparse.Namespace) -> Path:
    """Keep the observed-state cache beside the manifest it describes."""

    manifest_path = Path(getattr(args, "manifest", None) or DEFAULT_MANIFEST)
    return manifest_path.parent / "cache" / DEFAULT_CACHE_PATH.name


def _operational_manifest(
    manifest: dict[str, Any], args: argparse.Namespace
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]] | None, dict[str, Any]]:
    """Return the manifest planning should use, its freshness, drift and notices.

    The notices are output keys a caller merges into its payload as they are;
    each is present only when there is something to say.

    Resolution order (D1, R35): an explicit `--operational-snapshot` is used
    exactly as given; `--offline` uses local intent only; otherwise the
    auto-refreshed cache (or a fresh fetch) supplies observed state. A failed
    auto-fetch raises `FreshnessError` rather than silently answering from
    stale local intent.
    """

    resolution = resolve_snapshot(
        manifest,
        snapshot_path=getattr(args, "operational_snapshot", None),
        offline=getattr(args, "offline", False),
        max_age_seconds=getattr(args, "max_age", DEFAULT_MAX_AGE_SECONDS),
        fetch_snapshot=lambda: _read_snapshot(None, manifest, args.backend),
        cache_path=_cache_path(args),
    )
    if resolution.snapshot is None:
        return manifest, resolution.freshness, None, {}
    composed, differences = compose_operational_state(manifest, resolution.snapshot)
    notices = {
        "manifest_behind": manifest_behind(manifest, resolution.snapshot),
        "closed_issues_not_done": closed_issues_not_done(composed, resolution.snapshot),
    }
    return (
        composed,
        resolution.freshness,
        differences,
        {name: notice for name, notice in notices.items() if notice is not None},
    )


def _readable_state(
    manifest: dict[str, Any], args: argparse.Namespace
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the items `show` and `summary` answer from, and a label for them.

    Both stay local by default: they are also how an item is looked up while it
    is being written, which must work without GitHub.
    """

    if args.observed:
        composed, freshness, _, notices = _operational_manifest(manifest, args)
        return composed, {
            "operational_state": "github",
            "freshness": freshness,
            **notices,
        }
    return manifest, {
        "operational_state": "local-intent",
        "hint": "Status and Sprint are the manifest's. Add --observed for GitHub's.",
    }


def _receipt_file(
    kind: str, raw_plan: dict[str, Any], args: argparse.Namespace
) -> ReceiptFile:
    """Settle where this apply is journaled before anything reaches GitHub."""

    args._receipt_file = ReceiptFile(plan_name(kind, raw_plan), args.receipt)
    return args._receipt_file


def _parse_transitions(
    status_arguments: Sequence[str] | None,
    sprint_arguments: Sequence[str] | None,
    sprint_field: str,
) -> dict[str, dict[str, Any]]:
    transitions: dict[str, dict[str, Any]] = {}
    for field_name, raw_values in (
        ("Status", status_arguments or []),
        (sprint_field, sprint_arguments or []),
    ):
        for raw in raw_values:
            item_id, separator, value = raw.partition("=")
            if not separator or not item_id.strip() or not value.strip():
                raise ManifestError(
                    f"Transition '{raw}' must be written as ID={field_name.upper()}"
                )
            transitions.setdefault(item_id.strip(), {})[field_name] = value.strip()
    return transitions


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        status = _main(args)
    except BaseException as error:
        _record_usage(args, "error", type(error).__name__)
        raise
    failure = getattr(args, "_failure_class", None)
    if status == 0:
        outcome = "ok"
    elif failure == GitHubApiError.__name__:
        outcome = "error"
    else:
        outcome = "refused"
    _record_usage(args, outcome, failure)
    return status


def _record_usage(args: argparse.Namespace, outcome: str, error_class: str | None) -> None:
    """One event per command in a project that opted in (R37), else a no-op.

    Usage commands manage the ledger itself and are not recorded as usage.
    """

    command = getattr(args, "command", "") or ""
    if command and command != "usage":
        record_event(command, outcome, error_class)


def _main(args: argparse.Namespace) -> int:
    try:
        return _dispatch(args)
    except (
        ManifestError,
        StaleManifestError,
        GitHubAccessError,
        GitHubApiError,
        ApplyAuthorizationError,
        BootstrapAuthorizationError,
        IterationAuthorizationError,
        ScaffoldAuthorizationError,
        CapabilityError,
        FreshnessError,
        FileExistsError,
        UsageError,
    ) as error:
        args._failure_class = type(error).__name__
        # A rejected write should read as a decision, not a stack trace. The
        # receipt already records the exact failing action; this is the line the
        # operator sees, so it names the failure and, where the cause is known,
        # what to do about it.
        failure: dict[str, Any] = {
            "error": type(error).__name__,
            "message": str(error),
        }
        if isinstance(error, FileExistsError):
            hint = "Keep the existing file, or pass --force to replace it."
        else:
            # Until a receipt starts, nothing was written, so a failure is a
            # failed read whichever command it stopped.
            cause = error.__cause__ if isinstance(error, FreshnessError) else error
            hint = read_failure_hint(cause) if cause is not None else None
        # Only a receipt this command started describes this failure.
        receipt_file = getattr(args, "_receipt_file", None)
        if receipt_file is not None and receipt_file.started:
            hint = failure_hint(getattr(args, "command", "") or "", {}, error)
            try:
                recorded = json.loads(receipt_file.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):  # pragma: no cover - unreadable
                recorded = {}
            if isinstance(recorded, dict):
                failure["receipt"] = str(receipt_file.path)
                for key in ("status", "applied_actions", "total_actions"):
                    if key in recorded:
                        failure[key] = recorded[key]
                if recorded.get("failed_action"):
                    failure["failed_action"] = recorded["failed_action"]
                hint = recorded.get("hint") or hint
            if getattr(args, "command", "") == "import-apply":
                # Marked on GitHub but not in the manifest yet: planning again
                # would skip these issues, and only reconciling records them.
                recovery = (
                    "Run import-reconcile to record the issues already marked on "
                    "GitHub, then plan the rest again."
                )
                hint = f"{hint} {recovery}" if hint else recovery
        if hint:
            failure["hint"] = hint
        print(json.dumps(failure, indent=2, sort_keys=True), file=sys.stderr)
        return 1


def _dispatch(args: argparse.Namespace) -> int:

    if args.command == "usage":
        return _usage(args)

    if args.command == "init":
        _require_bare_repository(args.owner, args.repository)
        path = Path(args.manifest)
        data = default_manifest(args.owner, args.repository, args.project_number)
        _write_json(path, data, force=args.force)
        ignore_generated_files(path)
        _print_json({"manifest": str(path), "schema_version": data["schema_version"]})
        return 0

    if args.command == "init-plan":
        if args.owner is None and args.repository is None:
            args.owner, args.repository = repository_from_remote() or (None, None)
        if args.owner is None or args.repository is None:
            raise ManifestError(
                "Pass both --owner and --repository. They can be left out together "
                "only in a clone whose origin remote is on github.com"
            )
        _require_bare_repository(args.owner, args.repository)
        if args.snapshot:
            discovery = read_json_file(args.snapshot, "Snapshot file")
        else:
            transport = _transport(args.backend)
            require_repository_access(transport, args.owner, args.repository)
            discovery = GitHubProjectDiscoveryReader(
                transport,
                owner=args.owner,
                repository=args.repository,
                project_title=args.project_title,
                project_number=args.project_number,
            ).read()
        plan = build_bootstrap_plan(
            args.owner,
            args.repository,
            discovery,
            project_title=args.project_title,
            project_number=args.project_number,
        )
        payload = name_plan(
            "init", plan.as_dict(), name=args.name, output=args.output
        )
        if args.output:
            _write_json(Path(args.output), payload)
            _print_json(
                {
                    "plan": args.output,
                    "repository": f"{plan.owner}/{plan.repository}",
                    "name": payload["name"],
                    "digest": plan.digest,
                    "actions": len(plan.actions),
                    "project": plan.project,
                }
            )
        else:
            _print_json(payload)
        return 0

    if args.command == "init-apply":
        manifest_path = Path(args.manifest)
        if manifest_path.exists() and not args.force:
            raise FileExistsError(
                f"Refusing to overwrite: {manifest_path} already exists"
            )
        raw_plan = read_json_file(args.plan, "Plan file")
        plan = bootstrap_plan_from_dict(raw_plan)
        receipt_file = _receipt_file("init", raw_plan, args)
        transport = _transport(args.backend)
        discovery = GitHubProjectDiscoveryReader(
            transport,
            owner=plan.owner,
            repository=plan.repository,
            project_title=plan.project_title,
            project_number=plan.requested_project_number,
        ).read()
        service = GitHubService(
            transport,
            owner=plan.owner,
            repository=plan.repository,
            project_number=plan.project["number"] if plan.project else 1,
        )
        # A partially failed apply still changed GitHub, so the cache is
        # dropped before the first write rather than after a clean finish.
        invalidate_cache(_cache_path(args))
        require_capabilities(transport, [a.kind for a in plan.actions])
        result = apply_bootstrap_plan(
            plan,
            executor=BootstrapExecutor(service),
            confirmation=args.confirm,
            discovery_snapshot=discovery,
            journal=receipt_file.write,
        )
        manifest = default_manifest(
            plan.owner, plan.repository, result.project["number"]
        )
        _write_json(manifest_path, manifest, force=args.force)
        gitignore = ignore_generated_files(manifest_path)

        # Creation returns identity, but GitHub may also create default fields/views.
        # Refresh those before proposing the separately reviewed scaffold plan.
        snapshot = GitHubScaffoldSnapshotReader(
            transport,
            owner=plan.owner,
            repository=plan.repository,
            project_number=result.project["number"],
        ).read()
        next_plan = build_scaffold_plan(manifest, snapshot)
        next_payload = name_plan(
            "scaffold", next_plan.as_dict(), output=args.scaffold_plan
        )
        if args.scaffold_plan:
            _write_json(Path(args.scaffold_plan), next_payload)
        _print_json(
            {
                "manifest": str(manifest_path),
                "gitignore": gitignore,
                "project": result.project,
                **receipt_file.identity(),
                "plan_digest": plan.digest,
                "applied_actions": result.applied_actions,
                "scaffold_plan": args.scaffold_plan,
                "scaffold_name": next_payload["name"],
                "scaffold_digest": next_plan.digest,
                "scaffold_actions": len(next_plan.actions),
            }
        )
        return 0

    # Hashed before it is read: a save compares against the version this command
    # worked from, so an edit made in the meantime is never overwritten.
    manifest_path = Path(args.manifest)
    loaded_sha256 = file_sha256(manifest_path) if manifest_path.is_file() else None
    manifest = load_manifest(args.manifest)
    if args.command == "capabilities":
        report = inspect_route(_transport(args.backend), sorted(ACTION_CAPABILITIES))
        _print_json(report.as_dict())
        return 0
    if args.command == "validate":
        _print_json(
            {
                "valid": True,
                "schema_version": manifest["schema_version"],
                "items": len(manifest["items"]),
            }
        )
        return 0
    if args.command == "prioritize":
        planning, freshness, differences, notices = _operational_manifest(manifest, args)
        done_statuses = set(planning["workflow"]["done_statuses"])
        ranked = [
            entry
            for entry in prioritize(planning)
            if args.include_completed or entry.status not in done_statuses
        ]
        items = [asdict(entry) for entry in ranked[: max(args.limit, 0)]]
        payload: dict[str, Any] = {"count": len(items), "items": items}
        payload["operational_state"] = (
            "github" if differences is not None else "local-intent"
        )
        payload["freshness"] = freshness
        payload.update(notices)
        if args.report_operational_drift and differences is not None:
            payload["operational_drift"] = differences
        _print_json(payload)
        return 0
    if args.command == "next":
        planning, freshness, differences, notices = _operational_manifest(manifest, args)
        item, passed_over = explain_next(planning, limit=max(args.explain, 0))
        payload = {
            "item": asdict(item) if item else None,
            "passed_over": passed_over,
            "operational_state": (
                "github" if differences is not None else "local-intent"
            ),
            "freshness": freshness,
        }
        payload.update(notices)
        if args.report_operational_drift and differences is not None:
            payload["operational_drift"] = differences
        _print_json(payload)
        return 0
    if args.command == "gantt":
        planning, freshness, differences, notices = _operational_manifest(manifest, args)
        schedule = build_schedule(
            planning,
            start=args.start,
            days_per_effort=args.days_per_effort,
            lanes=args.lanes,
            include_completed=args.include_completed,
        )
        # The chart names the command that reproduces it, so an offline
        # projection says so: rerun without the flag it would read GitHub.
        command = (
            f"abk gantt {'--offline ' if args.offline else ''}--lanes {args.lanes} "
            f"--days-per-effort {args.days_per_effort}"
        )
        if args.format == "json":
            payload = schedule.as_dict()
            payload["operational_state"] = (
                "github" if differences is not None else "local-intent"
            )
            payload["freshness"] = freshness
            payload.update(notices)
            if args.report_operational_drift and differences is not None:
                payload["operational_drift"] = differences
            if args.output:
                _write_json(Path(args.output), payload)
                _print_json({"schedule": args.output, "items": len(schedule.items)})
            else:
                _print_json(payload)
            return 0
        rendered = (
            render_mermaid(schedule, title=args.title)
            if args.format == "mermaid"
            else render_markdown(schedule, title=args.title, command=command)
        )
        if args.output:
            path = Path(args.output)
            path.parent.mkdir(parents=True, exist_ok=True)
            if not rendered.endswith("\n"):
                rendered += "\n"
            path.write_text(rendered, encoding="utf-8")
            _print_json(
                {
                    "chart": args.output,
                    "items": len(schedule.items),
                    "start": schedule.start.isoformat(),
                    "end": schedule.end.isoformat(),
                    "critical_path": schedule.critical_path,
                }
            )
        else:
            _print_text(rendered)
        return 0
    if args.command == "sprint-plan":
        project_snapshot = None
        if args.sprint:
            if args.offline and not args.snapshot:
                raise ManifestError(
                    "--offline with --sprint needs --snapshot: the sprint's dates "
                    "are only on GitHub. Pass a file saved earlier with "
                    "scaffold-snapshot, or leave out --sprint"
                )
            if args.snapshot:
                project_snapshot = read_json_file(args.snapshot, "Snapshot file")
            else:
                github = manifest["github"]
                project_snapshot = GitHubScaffoldSnapshotReader(
                    _transport(args.backend),
                    owner=github["owner"],
                    repository=github["repository"],
                    project_number=github["project_number"],
                ).read()
        planning, freshness, differences, notices = _operational_manifest(manifest, args)
        plan = plan_sprint(
            planning,
            capacity=args.capacity,
            sprint=args.sprint,
            project_snapshot=project_snapshot,
            as_of=args.as_of,
            carryover=set(args.carryover or ()),
        )
        payload = sprint_plan_payload(plan, skipped_limit=args.skipped_limit)
        payload["operational_state"] = (
            "github" if differences is not None else "local-intent"
        )
        payload["freshness"] = freshness
        payload.update(notices)
        if args.report_operational_drift and differences is not None:
            payload["operational_drift"] = differences
        _print_json(payload)
        return 0
    if args.command == "show":
        if all(entry["id"] != args.item_id for entry in manifest["items"]):
            raise ManifestError(f"Backlog item '{args.item_id}' was not found")
        source, label = _readable_state(manifest, args)
        item = next(entry for entry in source["items"] if entry["id"] == args.item_id)
        score = next(entry for entry in prioritize(source) if entry.id == args.item_id)
        _print_json({"item": item, "scores": asdict(score), **label})
        return 0
    if args.command == "summary":
        source, label = _readable_state(manifest, args)
        by_type: dict[str, int] = {}
        by_status: dict[str, int] = {}
        for item in source["items"]:
            by_type[item["type"]] = by_type.get(item["type"], 0) + 1
            by_status[item["status"]] = by_status.get(item["status"], 0) + 1
        _print_json(
            {
                "items": len(manifest["items"]),
                "by_type": dict(sorted(by_type.items())),
                "by_status": dict(sorted(by_status.items())),
                **label,
            }
        )
        return 0
    if args.command in {"item-add", "item-update"}:
        payload = read_json_file(args.input, "Item file")
        if args.command == "item-add":
            updated, item_id = add_item(manifest, payload)
        else:
            item_id = args.item_id
            updated = update_item(manifest, item_id, payload)
        result_hash = save_manifest(
            manifest_path, updated, expected_sha256=loaded_sha256
        )
        _print_json({"item_id": item_id, "manifest_sha256": result_hash})
        return 0
    if args.command == "snapshot":
        snapshot = _read_snapshot(None, manifest, args.backend)
        # A manual snapshot reads the manifest's own target, so it doubles as
        # a refresh of the auto-fresh planning cache: the next planning
        # command need not refetch what an operator just pulled by hand.
        try_write_cache(_cache_path(args), manifest, snapshot)
        if args.output:
            _write_json(Path(args.output), snapshot)
            _print_json({"snapshot": args.output, "issues": len(snapshot["issues"])})
        else:
            _print_json(snapshot)
        return 0
    if args.command == "observe":
        resolution = resolve_snapshot(
            manifest,
            snapshot_path=args.offline_snapshot,
            offline=False,
            max_age_seconds=args.max_age,
            fetch_snapshot=lambda: _read_snapshot(None, manifest, args.backend),
            cache_path=_cache_path(args),
        )
        source = resolution.freshness["source"]
        if source == "explicit":
            route = "offline-snapshot"
            observed_at = resolution.freshness.get("observed_at") or utc_now_iso()
        elif source == "cache":
            route = "cache"
            observed_at = resolution.freshness["observed_at"]
        else:
            route = args.backend
            observed_at = resolution.freshness["observed_at"]
        document = observed_state(manifest, resolution.snapshot, observed_at, route)
        if args.output:
            _write_json(Path(args.output), document)
            _print_json(
                {
                    "output": args.output,
                    "items": len(document["items"]),
                    "digest": document["digest"],
                }
            )
        else:
            _print_json(document)
        return 0
    if args.command in {"import-plan", "import-apply", "import-reconcile"}:
        github = manifest["github"]
        transport = _transport(args.backend)
        reader = GitHubSnapshotReader(
            transport,
            owner=github["owner"],
            repository=github["repository"],
            project_number=github["project_number"],
        )
        if args.command == "import-plan":
            if args.snapshot:
                unmanaged = read_json_file(args.snapshot, "Snapshot file")
            else:
                unmanaged = reader.read_unmanaged(
                    with_relationships=args.infer_relationships
                )
            plan = build_import_plan(
                manifest,
                unmanaged,
                include=set(args.include) if args.include else None,
                limit=args.limit,
                allow_duplicate_titles=args.allow_duplicate_titles,
                infer_relationships=args.infer_relationships,
            )
            payload = name_plan(
                "import", plan.as_dict(), name=args.name, output=args.output
            )
            if args.output:
                _write_json(Path(args.output), payload)
                _print_json(
                    {
                        "plan": args.output,
                        "name": payload["name"],
                        "digest": plan.digest,
                        "actions": len(plan.actions),
                        "unmanaged_issues": len(unmanaged),
                        "skipped": len(plan.skipped),
                        "inferred_relationships": sum(
                            bool(item["parent"]) + len(item["depends_on"])
                            for item in plan.items
                        ),
                        "withheld_relationships": len(plan.withheld_relationships),
                        "orphans": [
                            issue["abk_id"]
                            for issue in find_orphans(
                                manifest, reader.read_marked_issues()
                            )
                        ],
                    }
                )
            else:
                _print_json(payload)
            return 0

        if args.command == "import-reconcile":
            marked = reader.read_marked_issues(
                with_relationships=args.infer_relationships
            )
            if find_orphans(manifest, marked):
                # Scores, Status and Sprint are on the Project card, which the
                # issue listing does not show.
                observed = {
                    issue["number"]: issue.get("project_fields")
                    for issue in reader.read()["issues"]
                }
                for issue in marked:
                    issue["project_fields"] = observed.get(issue["number"])
            merged, recovered, withheld = reconcile_orphans(
                manifest,
                marked,
                infer_relationships=args.infer_relationships,
            )
            if recovered:
                save_manifest(
                    Path(args.manifest),
                    merged,
                    expected_sha256=loaded_sha256,
                )
            composed_items = [entry["id"] for entry in recovered if entry.get("guid")]
            _print_json(
                {
                    "manifest": args.manifest,
                    "recovered": [entry["id"] for entry in recovered],
                    "withheld_relationships": withheld,
                    **(
                        {
                            "hint": (
                                "GitHub does not hold maturity. Set it with "
                                "item-update on each recovered item that is ready "
                                "to schedule; until then planning passes it over."
                            )
                        }
                        if recovered
                        else {}
                    ),
                    **(
                        {
                            "framework_items": {
                                "items": composed_items,
                                "hint": (
                                    "aio-agentic-sdlc owns these items' "
                                    "framework_score, and GitHub does not hold it. "
                                    "Export them again before the next sync, or it "
                                    "rewrites their Priority on the kit's own scale."
                                ),
                            }
                        }
                        if composed_items
                        else {}
                    ),
                }
            )
            return 0

        raw_plan = read_json_file(args.plan, "Plan file")
        plan = import_plan_from_dict(raw_plan)
        receipt_file = _receipt_file("import", raw_plan, args)
        fresh_manifest = load_manifest(args.manifest)
        # A plan that proposed relationships was digested over them, so the
        # drift check has to compare against the same observation.
        unmanaged = reader.read_unmanaged(
            with_relationships=plan.infer_relationships
        )
        service = GitHubService(
            transport,
            owner=github["owner"],
            repository=github["repository"],
            project_number=github["project_number"],
            issue_type_mode=github["issue_type_mode"],
        )
        # A partially failed apply still changed GitHub, so the cache is
        # dropped before the first write rather than after a clean finish.
        invalidate_cache(_cache_path(args))
        require_capabilities(transport, [a.kind for a in plan.actions])
        applied = apply_import_plan(
            plan,
            executor=ImportExecutor(service),
            confirmation=args.confirm,
            manifest=fresh_manifest,
            unmanaged_issues=unmanaged,
            journal=receipt_file.write,
        )
        # Marking issues takes a while, and another command may have added items
        # meanwhile. The adopted items join the manifest as it is now.
        current_sha256 = file_sha256(manifest_path)
        merged = merge_imported_items(load_manifest(manifest_path), plan.items)
        save_manifest(manifest_path, merged, expected_sha256=current_sha256)
        _print_json(
            {
                **_receipt_summary(applied),
                **receipt_file.identity(),
                "manifest": args.manifest,
                "imported_items": [item["id"] for item in plan.items],
            }
        )
        return 0
    if args.command == "sync-plan":
        snapshot = _read_snapshot(args.snapshot, manifest, args.backend)
        iteration = manifest["workflow"].get("iteration") or {}
        plan = build_sync_plan(
            manifest,
            snapshot,
            manage_body=not args.preserve_body,
            transitions=_parse_transitions(
                args.transition,
                args.transition_sprint,
                iteration.get("field", "Sprint"),
            ),
            overwrite_remote_edits=args.overwrite_remote_edit,
        )
        payload = name_plan(
            "sync", plan.as_dict(), name=args.name, output=args.output
        )
        composed, _ = compose_operational_state(manifest, snapshot)
        disagreeing = closed_issues_not_done(composed, snapshot)
        if args.output:
            _write_json(Path(args.output), payload)
            _print_json(
                {
                    "plan": args.output,
                    "name": payload["name"],
                    "digest": plan.digest,
                    "actions": len(plan.actions),
                    "action_kinds": dict(Counter(a.kind for a in plan.actions)),
                    "first_body_rewrites": first_body_rewrites(plan),
                    "priority_only": plan.priority_only,
                    "issue_closures": plan.issue_closures,
                    "undeclared_links": plan.undeclared_links,
                    "held_remote_edits": plan.held_remote_edits,
                    **({"closed_issues_not_done": disagreeing} if disagreeing else {}),
                }
            )
        else:
            _print_json(payload)
        return 0
    if args.command == "sync-apply":
        raw_plan = read_json_file(args.plan, "Plan file")
        plan = sync_plan_from_dict(raw_plan)
        receipt_file = _receipt_file("sync", raw_plan, args)
        fresh_manifest = load_manifest(args.manifest)
        github = fresh_manifest["github"]
        transport = _transport(args.backend)
        reader = GitHubSnapshotReader(
            transport,
            owner=github["owner"],
            repository=github["repository"],
            project_number=github["project_number"],
        )
        snapshot = reader.read()
        service = GitHubService(
            transport,
            owner=github["owner"],
            repository=github["repository"],
            project_number=github["project_number"],
            issue_type_mode=github["issue_type_mode"],
        )
        # A partially failed apply still changed GitHub, so the cache is
        # dropped before the first write rather than after a clean finish.
        invalidate_cache(_cache_path(args))
        require_capabilities(transport, [a.kind for a in plan.actions])
        receipt = apply_plan(
            plan,
            executor=GitHubPlanExecutor(service, remote_snapshot=snapshot),
            confirmation=args.confirm,
            manifest=fresh_manifest,
            remote_snapshot=snapshot,
            journal=receipt_file.write,
        )
        verification = verify_sync_apply(
            plan, fresh_manifest, reader.read, window=args.verify_window
        )
        receipt = receipt_file.write(
            replace(receipt, verification=verification.as_dict())
        )
        _print_json({**_receipt_summary(receipt), "receipt": str(receipt_file.path)})
        return 0 if verification.converged else 1
    if args.command in {"scaffold-snapshot", "scaffold-plan"}:
        github = manifest["github"]
        if args.command == "scaffold-plan" and args.snapshot:
            snapshot = read_json_file(args.snapshot, "Snapshot file")
        else:
            snapshot = GitHubScaffoldSnapshotReader(
                _transport(args.backend),
                owner=github["owner"],
                repository=github["repository"],
                project_number=github["project_number"],
            ).read()
        if args.command == "scaffold-snapshot":
            if args.output:
                _write_json(Path(args.output), snapshot)
                _print_json({"snapshot": args.output})
            else:
                _print_json(snapshot)
            return 0
        plan = build_scaffold_plan(manifest, snapshot)
        payload = name_plan(
            "scaffold", plan.as_dict(), name=args.name, output=args.output
        )
        if args.output:
            _write_json(Path(args.output), payload)
            summary = {
                "plan": args.output,
                "name": payload["name"],
                "digest": plan.digest,
                "actions": len(plan.actions),
                "converges_in_one_apply": plan.follow_up is None,
            }
            if plan.follow_up:
                summary["follow_up"] = plan.follow_up
            _print_json(summary)
        else:
            _print_json(payload)
        return 0
    if args.command == "iteration-plan":
        github = manifest["github"]
        if args.snapshot:
            snapshot = read_json_file(args.snapshot, "Snapshot file")
        else:
            snapshot = GitHubScaffoldSnapshotReader(
                _transport(args.backend),
                owner=github["owner"],
                repository=github["repository"],
                project_number=github["project_number"],
            ).read()
        plan = build_iteration_plan(
            manifest, snapshot, target=args.target, as_of=args.as_of
        )
        payload = name_plan(
            "iteration", plan.as_dict(), name=args.name, output=args.output
        )
        if args.output:
            _write_json(Path(args.output), payload)
            _print_json(
                {
                    "plan": args.output,
                    "name": payload["name"],
                    "digest": plan.digest,
                    "target": plan.target,
                    "resolved_title": plan.resolved_title,
                    # Whether items can be assigned already, not whether the
                    # plan can be applied.
                    "ready": plan.ready,
                    "next_step": (
                        f"'{plan.resolved_title}' exists; items can be assigned to it"
                        if plan.ready
                        else f"Review and apply this plan to create "
                        f"'{plan.resolved_title}'; items can be assigned to it after that"
                    ),
                    "actions": len(plan.actions),
                }
            )
        else:
            _print_json(payload)
        return 0
    if args.command == "iteration-apply":
        raw_plan = read_json_file(args.plan, "Plan file")
        plan = iteration_plan_from_dict(raw_plan)
        receipt_file = _receipt_file("iteration", raw_plan, args)
        fresh_manifest = load_manifest(args.manifest)
        github = fresh_manifest["github"]
        transport = _transport(args.backend)
        reader = GitHubScaffoldSnapshotReader(
            transport,
            owner=github["owner"],
            repository=github["repository"],
            project_number=github["project_number"],
        )
        snapshot = reader.read()
        service = GitHubService(
            transport,
            owner=github["owner"],
            repository=github["repository"],
            project_number=github["project_number"],
            issue_type_mode=github["issue_type_mode"],
        )
        # A partially failed apply still changed GitHub, so the cache is
        # dropped before the first write rather than after a clean finish.
        invalidate_cache(_cache_path(args))
        require_capabilities(transport, [a.kind for a in plan.actions])
        result = apply_iteration_plan(
            plan,
            executor=GitHubScaffoldExecutor(service),
            confirmation=args.confirm,
            manifest=fresh_manifest,
            project_snapshot=snapshot,
            journal=receipt_file.write,
        )
        try:
            verified = verify_iteration_apply(plan, fresh_manifest, reader.read())
        except (ManifestError, IterationAuthorizationError) as error:
            if not plan.actions:
                raise
            raise IterationAuthorizationError(
                f"{error}. The schedule was already written, so items may have lost "
                "their sprint: check them in the Project before planning again"
            ) from error
        _print_json(
            {
                **_receipt_summary(result),
                **receipt_file.identity(),
                "verified": True,
                "resolved_title": verified.resolved_title,
                "resolved_iteration_id": verified.resolved_iteration_id,
                "remaining_actions": len(verified.actions),
            }
        )
        return 0
    if args.command == "scaffold-apply":
        raw_plan = read_json_file(args.plan, "Plan file")
        plan = scaffold_plan_from_dict(raw_plan)
        receipt_file = _receipt_file("scaffold", raw_plan, args)
        fresh_manifest = load_manifest(args.manifest)
        github = fresh_manifest["github"]
        transport = _transport(args.backend)
        snapshot = GitHubScaffoldSnapshotReader(
            transport,
            owner=github["owner"],
            repository=github["repository"],
            project_number=github["project_number"],
        ).read()
        service = GitHubService(
            transport,
            owner=github["owner"],
            repository=github["repository"],
            project_number=github["project_number"],
            issue_type_mode=github["issue_type_mode"],
        )
        # A partially failed apply still changed GitHub, so the cache is
        # dropped before the first write rather than after a clean finish.
        invalidate_cache(_cache_path(args))
        require_capabilities(transport, [a.kind for a in plan.actions])
        receipt = apply_scaffold_plan(
            plan,
            executor=GitHubScaffoldExecutor(service),
            confirmation=args.confirm,
            manifest=fresh_manifest,
            project_snapshot=snapshot,
            journal=receipt_file.write,
        )
        _print_json({**_receipt_summary(receipt), **receipt_file.identity()})
        return 0
    raise AssertionError(f"Unhandled command: {args.command}")


def _usage(args: argparse.Namespace) -> int:
    action = args.usage_command
    if action == "enable":
        _print_json(usage.enable())
    elif action == "disable":
        _print_json(usage.disable())
    elif action == "purge":
        _print_json(usage.purge())
    elif action == "feedback":
        _print_json(
            usage.add_feedback(
                args.verdict,
                source=args.source,
                friction=args.friction,
                run_id=args.run_id,
            )
        )
    elif action == "report":
        report = usage.build_report(args.root or ["."])
        if args.share:
            print(usage.render_report_markdown(report), end="")
        else:
            _print_json(report)
    elif action == "publish":
        _print_json(usage.publish(".", _transport(args.backend)))
    return 0

