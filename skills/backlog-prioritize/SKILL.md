---
name: backlog-prioritize
description: Rank an Agentic Backlog Kit manifest, select its next executable item with the reasons it passed others over, or project the backlog onto a timeline as a Gantt chart, using deterministic Impact, Effort, Dependency, Enabler, and Business Value scoring. Use for prioritization, sequencing, scheduling, and answering what to work on next; not for subjective re-scoring without evidence.
---

# Prioritize backlog work

1. Locate the plugin root and run `python <plugin-root>/scripts/backlog.py validate`.
2. Run `prioritize --limit N` for a ranked slice or `next` for one executable item. Keep the slice as small as the request permits.
3. Ranking and selection read fresh operational state by default, auto-refreshing a short-lived local cache; pass `--offline` only when there is no network access. Either way, read `operational_state` and `freshness` before reporting an answer as current, and surface `manifest_behind` if it appears - it means GitHub tracks items this manifest does not yet know about. Surface `closed_issues_not_done` too: those issues are closed but still rank as open work, so ask whether they are finished before recommending one.
4. Report what `next` passed over. `--explain N` returns the higher-ranked items that were not selected, each with its reason — unrefined, waiting on a named dependency, explicitly blocked, or a container whose children carry the work — with actionable reasons before structural ones. Report those alongside the selection, because a selection nobody can audit cannot be picked up by whoever comes next. A container with no children is treated as work by both `next` and `gantt`: it is undecomposed, not a grouping.
5. Treat engine output as the deterministic result. Do not reorder by intuition. If the ranking looks wrong, inspect the affected items with `show ITEM_ID --observed`, explain which input or dependency causes it, and propose a manifest update.
6. Never assign missing scores or dependencies silently. Use `$backlog-ingest` when refinement is required.
7. Use `gantt` when the request is about sequence over time, a roadmap view, or a chart. Read [references/scheduling.md](references/scheduling.md) first, and state the basis with the chart: durations are effort points times one declared factor, order is the declared dependency graph, and there is no velocity history behind the dates. Never present it as a delivery estimate, and never raise `--lanes` to make a date look better — that measures the lane count, not the work.

When the selected item is handed to an agent to implement, tell it to link the pull request to the work. GitHub closes an issue when a pull request whose body says `Closes #N` merges, and the Project's workflow then marks it Done, so closure follows the merge as evidence rather than anyone's memory:

- Put one closing keyword (`Closes #N`) in the pull request body for each kit-managed issue the pull request completes. Find `N` with `observe`, which maps each stable item ID to its issue number, or from the issue carrying the hidden marker `agentic-backlog-kit:id=ITEM_ID`. Never guess a number.
- Do not close a parent (Feature, Epic, Initiative) this way unless the pull request itself completes the parent's acceptance criteria. Finishing one child does not finish the parent; reference it without a closing keyword, such as `Part of #N`.
- A pull request that only advances an item, without meeting its acceptance criteria, references it without a closing keyword.

Default base score is `Impact*2 + BusinessValue*2 + EnablerValue + (6-Effort)`. Each prerequisite receives 25% of each direct dependent's final score. The final list is dependency-valid; completed items score zero, and blocked or unrefined items are not returned by `next`.

When any item carries a `framework_score` from aio-agentic-sdlc, those items keep that score and the others use the framework's formula, `Impact + (5-Effort)` plus 50% of each direct dependent's final score. Business Value and Enabler Value then have no effect; say so if the user asks why changing them did nothing.

Report IDs, concise titles, base/final scores, material dependency effects, the next executable item, and what it passed over. This workflow does not mutate GitHub.

If the kit itself fails, contradicts its documentation or gives a wrong result, use `$report-aegolius-bug`.
