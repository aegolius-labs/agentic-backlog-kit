---
name: backlog-sprint-plan
description: Build and optionally commit a capacity-bounded, dependency-safe sprint from an Agentic Backlog Kit manifest. Use for sprint selection and iteration assignment; do not use for general backlog ranking alone.
---

# Plan a sprint

1. Read [references/sprint-contract.md](references/sprint-contract.md) first, however the request is phrased; it holds the eligibility and commitment rules every later step applies. Then locate the plugin root and validate the manifest.
2. Refresh a Project scaffold snapshot whenever a sprint target is supplied. Accept an exact title, `@current`, or `@next`; never resolve those from remembered dates or board state.
3. Use the requested capacity, or the manifest default when none is supplied. Run `python <plugin-root>/scripts/backlog.py sprint-plan --capacity N --sprint TARGET --snapshot .agentic-backlog/cache/scaffold.json [--as-of YYYY-MM-DD]`.
4. Present the resolved title and GitHub iteration ID, selected items in returned order, committed/remaining effort, and only the most material skipped reasons. Do not manually add an item the engine excluded.
5. `ready_to_commit: false` means the target needs a reviewed lifecycle update. Save an `iteration-plan` with a short, unique, readable `--name`, present that name, its digest and the full preserved schedule, and run `iteration-apply` only after the user accepts that digest. The command refreshes before mutation, journals the action, refreshes again, and verifies that existing IDs/configuration were preserved. Then refresh and rerun sprint planning.
6. Planning alone is read-only. If the user asks to commit, proceed only when `ready_to_commit: true`; build one sync plan that moves every selected item GitHub already tracks, with `--transition-sprint ID="TITLE" --transition ID=Planned` per item and the resolved iteration title, never an alias. Only an item GitHub does not track yet is patched in the manifest instead. An ordinary sync never writes Sprint or Status for tracked items, so a manifest patch alone commits nothing. Then confirm and apply through `$backlog-sync-github`.
7. If standard Project views are missing, produce a scaffold plan before synchronization. Do not create the Kanban or sprint board ad hoc.

When committed items are handed to agents, each pull request carries `Closes #N` for every kit-managed issue it completes, and never for a parent unless it completes the parent's acceptance criteria. `$backlog-prioritize` states the full rule.

After a GitHub commit, refresh and re-plan to verify the current-sprint board and iteration assignments. Stop if the target is completed, ambiguous, overlapping, gapped, missing metadata, or changed identity.

If the kit itself fails, contradicts its documentation or gives a wrong result, use `$report-aegolius-bug`.
