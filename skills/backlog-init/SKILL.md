---
name: backlog-init
description: Initialize or repair an Agentic Backlog Kit manifest and scaffold its GitHub Project fields, labels, Kanban, sprint, backlog, and roadmap views. Use for first-time setup or when required GitHub backlog structure is missing; do not use for adding ordinary backlog items.
---

# Initialize a backlog

The Project belongs to the repository's owner, an organization or a personal account. Personal accounts have no native issue types, so use the `type:*` label fallback there. One manifest manages one repository and one Project.

Use GitHub Issues and the configured Project as the operational system of record. The tracked manifest is compact desired configuration, not a second live board.

1. Locate the plugin root, the folder that holds this `skills/` directory and `scripts/backlog.py`; use `python <plugin-root>/scripts/backlog.py` for deterministic operations.
2. `init-plan` takes the repository from the clone's `origin` remote and prints it; confirm it is the one the user means. Pass `--owner` and `--repository` together for another one. A Project title or number is optional. If it refuses because the repository is not ready, give the user every reason and its fix, then run it again.
3. If `.agentic-backlog/manifest.json` is absent, run `init-plan`. Project selection is deterministic; stop on ambiguous matches. When no match exists, the plan must show `project.create` explicitly.
4. Present the bootstrap actions, the plan name and the digest. Every plan command takes `--name`, a short, unique, readable name that its receipt shares; the engine names a plan that has none. Run `init-apply` only after the user accepts that exact digest. It refreshes GitHub, aborts before writes on drift, journals completed actions, captures the selected or created Project number in the new manifest, writes `.agentic-backlog/.gitignore` so only the manifest is committed, and emits a fresh scaffold plan from observed Project state. Never overwrite a manifest without an explicit request.
5. Present the scaffold action count, field/view/label summary, any view-configuration conflict, the plan name, and the digest. Planning remains the default. A same-name view is matching only when its complete managed configuration matches, not merely its name and layout.
6. Apply only after the user explicitly accepts that exact scaffold digest. Pass it to `scaffold-apply`, which refreshes GitHub and aborts before writes if the manifest, scaffold state, or action preconditions changed. When using GitHub MCP, perform the equivalent fresh-state check.
7. The launcher journals every completed bootstrap or scaffold action. After success or interruption, refresh and re-plan. Success means zero remaining actions, including zero view updates; otherwise report and separately confirm the residual plan without replaying the interrupted plan. Never delete and recreate a same-name view to bypass an unsupported update.
8. After the Sprint field exists, resolve `@current` or `@next` from a fresh full iteration snapshot. If a safe contiguous extension is required, use the separately reviewed `iteration-plan` and `iteration-apply` workflow; do not assign backlog items until its post-apply identity verification succeeds. Sprints default to 14 days from the day of `init-apply`. For another length or start date, edit `workflow.iteration` in the manifest before the first sprint is created, then plan again; the length is fixed after that.

For field mappings, permissions, and commands, read [references/scaffold.md](references/scaffold.md).

Report the manifest path, GitHub Project identity, applied changes, verification result, and any permission or issue-type fallbacks. At the end of a first setup, also settle whether agents may report defects in the kit itself: `$report-aegolius-bug` has the question. Ask it once, and skip it if it is already answered.

If the kit itself fails, contradicts its documentation or gives a wrong result, use `$report-aegolius-bug`.
