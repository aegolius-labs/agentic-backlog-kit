# Architecture

## Known correctness gaps and approved direction

The current implementation still treats manifest Status/Sprint as desired remote
values and can reselect previously assigned sprint work. The user approved fresh
GitHub authority for existing work; that behavior is proposed in
[R15/R16](remediation-plan.md#r15-operational-authority-f3), not implemented yet.
New items retain manifest defaults; changes to existing operational values will
require explicit reviewed transitions. The zero completed-score rule below is
also the intended contract; R18 fixes dependency boosts that currently violate it.
R17 addresses recursion sensitivity on deep dependency graphs.

## Authority and state

GitHub Issues and an organization-owned GitHub Project are the operational system of record. The tracked `.agentic-backlog/manifest.json` holds only:

- repository and Project identity;
- hierarchy and workflow configuration;
- scoring weights;
- stable agentic backlog IDs;
- desired issue content and planning metadata.

GitHub-owned operational data such as issue numbers, node IDs, Project item IDs, live assignees, and timestamps is discovered on demand. Snapshots, plans, and receipts live under ignored `.agentic-backlog/cache/` and `.agentic-backlog/receipts/` paths.

## Components

1. Focused plugin skills decide which workflow applies and collect only missing judgment inputs.
2. `scripts/backlog.py` exposes concise commands over the local engine.
3. Manifest validation rejects invalid references, hierarchy jumps, duplicate IDs, bad dimensions, and dependency cycles.
4. Scoring and capacity packing are pure local computations; a named sprint commitment additionally requires refreshed iteration identity and lifecycle state.
5. Snapshot readers retrieve only kit-managed issues, marked by `<!-- agentic-backlog-kit:id=...;schema=1 -->` (with `;guid=...` appended when the item carries a canonical GUID), plus their Project fields, complete managed view configuration, active/completed iterations, and relationships.
6. Reconciliation emits a canonical plan whose SHA-256 digest binds normalized manifest and remote-state fingerprints, planning options, action payloads, and action preconditions.
7. Executors accept only the exact reviewed digest, refresh GitHub, rebuild the plan from the freshly validated local manifest, and abort before mutation on any drift.
8. A plan and its receipt share one human-readable name, unique among the plans and receipts in the checkout (R39). No digest covers the name, so it never affects what a confirmation approves, and an apply claims a new receipt file before its first mutation and never replaces an existing one.
8. Apply journals its completed prefix after every action and records the failed action and error on interruption. Resumption always refreshes, replans, and requires confirmation of the new remaining plan rather than replaying the old plan.
9. Skills refresh and re-plan after apply; a successful reconciliation has zero remaining actions.

Project scaffolding preserves the IDs, colors, and descriptions of existing single-select options when extending the built-in Status field. This avoids clearing values already assigned to Project items.

Managed views are compared across layout, filter, ordered visible fields, horizontal and vertical grouping, and ordered sorting. Supported differences become reviewed update actions. Grouping and sorting differences fail closed because the current GitHub view-update input cannot change them safely; the kit does not delete and recreate a same-name view.

Project membership writes are subject to GitHub's eventual consistency. A
fresh read immediately after an apply can temporarily retain residual additions
even when the journaled actions succeeded. `sync-apply` therefore verifies
itself (S-R29-2): after the last write it re-reads and re-plans. A residual that
asks again, on the same item, for values the apply just wrote is lag, and is
re-read after waits that double from 2 seconds until `--verify-window` (default
60 seconds) is spent. A residual the apply did not write is drift at once,
because lag can only delay a write and never invents one; lag that outlasts the
window is drift too. The receipt's `verification` block records the outcome,
whether lag was observed, the number of reads and how long convergence took,
and the command exits non-zero on drift. It never replays the old plan: drift
requires a refresh and a newly confirmed plan.

The most common form of that lag is the Project item list itself: on
2026-09-24 `ProjectV2.items` omitted freshly added issues for over 25 minutes
while each issue's own `projectItems` already showed the membership. The
snapshot reader therefore asks every managed issue the list omitted for its own
Project items, in batches of 50, and counts it as in the configured Project
(matched by owner and number) with the fields found there. An issue absent from
both is still reported as not in the Project. A converged Project costs no
extra request.

Iteration lifecycle plans resolve exact titles, `@current`, or `@next` from canonical active/completed state. A schedule can be extended only from a contiguous, cadence-matching numeric title sequence. GitHub-owned iteration IDs and completion state are bound as preconditions and rechecked after refresh before assignment proceeds.

Native GitHub Projects access is a transport invariant, not an MCP-only feature. A compatible Codex GitHub integration/GitHub MCP, authenticated GitHub CLI, and direct GraphQL/REST API are peer execution routes over the same deterministic engine contract. Capability discovery must prove that a route exposes every operation and identity required by a plan. An incomplete MCP surface is reported and the workflow selects one complete route; writes from different transports are never silently mixed within one apply. The same canonical snapshot, plan, digest, receipt, and post-apply verification contract applies regardless of executor.

Both native routes retry a request GitHub refused for a rate limit: a 429, a 403 that GitHub marks as a primary or secondary limit, or a GraphQL `RATE_LIMITED` error that returned no data. The wait is the one GitHub names - `retry-after`, then the quota reset - or, for a secondary limit that names none, one minute doubled on each repeat. All waits in a run share one budget (300 seconds, five attempts per request); a wait that would overrun it is not started, and the run fails with the ordinary rate-limit hint. A rate-limit refusal is issued before any work is done, so retrying it cannot repeat a write. A timeout, a dropped connection or a server error leaves a write's outcome unknown and is never retried: the action fails, the receipt journals it, and the next plan re-reads state first. The CLI route asks `gh api` for response headers so both routes are told the same wait.

## Backlog mapping

| Backlog concept | GitHub representation |
| --- | --- |
| Initiative, Epic, Feature, Story/Bug, Task | Issue type when available; `type:*` label fallback |
| Hierarchy | Nested sub-issues |
| Dependency | Native issue `blocked by` relationship |
| Workflow state | Project `Status` single-select field |
| Sprint | Project `Sprint` iteration field |
| Impact, Effort, Business Value, Enabler Value, Priority | Project number fields |
| Kanban | Board view grouped by `Status` |
| Current sprint | Board view filtered by `Sprint:@current` |
| Roadmap | Roadmap view over open, non-done issues |

## Priority model

The default base score is:

```text
Impact*2 + BusinessValue*2 + EnablerValue + (6-Effort)
```

For each prerequisite, the engine adds 25% of every direct dependent's final score. It evaluates the acyclic dependency graph from dependents back to prerequisites, then emits a topological order whose ready queue is sorted by descending final score and stable item ID.

In a manifest that carries any `framework_score` from aio-agentic-sdlc, those items keep that score and every other item uses the framework's formula, `Impact + (5-Effort)` plus 50% of each direct dependent's final score, so all of them share one scale.

Completed items score zero. Blocked or unrefined items are not executable. Sprint planning considers only Story, Bug, and Task by default, never schedules a dependent before its prerequisite, and never exceeds capacity.

## Safety boundary

The current release creates and updates managed issues, Project membership and
fields, parent relationships, and missing dependencies. It does not delete
issues, remove relationships, archive Project items, or automatically close
completed issues. Those asymmetric operations are intentionally deferred
because an incomplete local manifest must not destroy remote work. The current
manifest is limited to one repository and one organization Project.
