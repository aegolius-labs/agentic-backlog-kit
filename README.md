# Agentic Backlog Kit

An agent plugin for managing GitHub Issues and Projects as a structured, deterministic Agile backlog. Claude Code, Codex and Antigravity are its supported hosts.

The kit combines focused skills with a zero-runtime-dependency Python engine. Agents use natural language for judgment-heavy work such as idea refinement, then hand validation, scoring, sprint packing, remote discovery, and synchronization to deterministic code. This keeps large backlogs out of model context and makes mutations reviewable.

## Supported configurations

Read this before installing.

- **Organization or personal account.** The Project belongs to the account that
  owns the repository, whether that is an organization or a personal account.
  GitHub Projects are free on every plan. Native issue types exist only in
  organizations, so a personal account always uses the `type:*` label
  fallback.
- **One repository and one Project per manifest.** Issues, sub-issues and
  dependencies are managed in that repository. A relationship that points into
  another repository is withheld with its reason during adoption and is never
  created, changed or removed by sync. Cross-repository backlogs are out of
  scope.
- **GitHub.com.** The kit has been validated against github.com only.
- **Access:** repository Issues read/write and Projects read/write on the owner,
  plus repository Contents to create or link a Project. With a classic token or
  `gh`, that is the `repo` and `project` scopes.

## What is included

- `Initiative -> Epic -> Feature -> Story/Bug -> Task` hierarchy backed by GitHub sub-issues; a small Task may also sit directly under a Feature.
- Native GitHub issue dependencies for blocking relationships.
- Impact, Effort, Business Value, Enabler Value, and recursive dependency scoring.
- Dependency-safe, capacity-aware sprint planning against refreshed active/completed iteration state.
- Project discovery/creation for the repository's organization or personal account, plus scaffolding for Status, Sprint, scoring fields, fallback type labels, and four fully reconciled views: Backlog, Kanban, Current Sprint, and Roadmap.
- Native GitHub Projects workflows through any complete supported transport: the Codex GitHub integration/GitHub MCP, authenticated GitHub CLI, or direct GraphQL/REST API.
- Dry-run planning by default and digest-confirmed apply operations.
- Compact per-item ingestion and optimistic, atomic manifest updates.

GitHub currently supports nested sub-issues, issue dependencies, issue types, Project iteration fields, and programmatic Project views. The kit maps directly to those native capabilities rather than encoding relationships only in issue text. See the [GitHub Issues documentation](https://docs.github.com/en/issues/tracking-your-work-with-issues/learning-about-issues/about-issues) and [Project view API](https://docs.github.com/en/rest/projects/views).

## Install

The kit ships one thin manifest per supported host over a single shared
`skills/` directory. Claude Code and Codex install it straight from this
GitHub repository, with no clone; both routes were verified from clean host
homes on 2026-10-06, see [docs/validation.md](docs/validation.md#remote-install-s-r30-1-2026-10-06).
Antigravity's manifest was validated and installed from a local checkout on
2026-11-06.

### Claude Code

```bash
claude plugin marketplace add aegolius-labs/agentic-backlog-kit
claude plugin install agentic-backlog-kit@aegolius-labs-backlog
```

`claude plugin list` then shows `agentic-backlog-kit@aegolius-labs-backlog`
enabled, with all seven skills: `backlog-adopt`, `backlog-ingest`,
`backlog-init`, `backlog-prioritize`, `backlog-sprint-plan`,
`backlog-sync-github` and `report-aegolius-bug`. Start a new session to load them.

To pin a [release](https://github.com/aegolius-labs/agentic-backlog-kit/releases)
instead of following `main`, add the marketplace at its tag:
`claude plugin marketplace add aegolius-labs/agentic-backlog-kit#vX.Y.Z`.

**Updating.** Refresh the marketplace, update, and restart Claude Code:

```bash
claude plugin marketplace update aegolius-labs-backlog
claude plugin update agentic-backlog-kit@aegolius-labs-backlog
```

Claude Code shows the plugin's version as a short commit id, such as
`704ab8e72a03`, not a release number. The Claude Code manifests declare no
version on purpose, so that each commit counts as a new version; see
[docs/release.md](docs/release.md). An install made before 2026-10-06 is stuck
at `0.2.0` and says it is already up to date: uninstall and install it once, and
updates work from then on.

Skill bodies use Codex's `$skill-name` syntax when one skill references another;
in Claude Code that means model invocation by description, or an explicit
`/agentic-backlog-kit:skill-name`. See [CLAUDE.md](CLAUDE.md) for host specifics,
including why no `.mcp.json` is declared.

### Codex

```bash
codex plugin marketplace add aegolius-labs/agentic-backlog-kit
codex plugin add agentic-backlog-kit@aegolius-labs-backlog
```

`codex plugin list` then shows the plugin `installed, enabled`; start a new
task to use it. Pin a release with `--ref vX.Y.Z` on the marketplace add.
`codex plugin marketplace upgrade` refreshes the installed copy in place.

### Antigravity

```bash
agy plugin install https://github.com/aegolius-labs/agentic-backlog-kit
```

Or install a checkout with `agy plugin install ./agentic-backlog-kit`.
`agy plugin list` then shows `agentic-backlog-kit` with its six skills. The
manifest is `.antigravity-plugin/plugin.json`. A local install and
`agy plugin validate` were verified with `agy` 1.3.3 on 2026-11-06; the
git-URL install follows Antigravity's documentation and has not yet been run.

### From a local clone

For testing unmerged changes, point either host at a checkout instead:
`claude plugin marketplace add ./agentic-backlog-kit`, or add the checkout to a
local Codex marketplace and follow OpenAI's
[complete-plugin test flow](https://developers.openai.com/plugins/deploy/connect-chatgpt#test-the-complete-plugin).
A machine-specific personal marketplace entry is intentionally not committed to
this public repository.

## Quick start

New to the kit? Follow [docs/quickstart.md](docs/quickstart.md). It goes from
install to a first converged sync, covering account type, token permissions,
and how to read a plan and its digest. The commands below are a reference.

Discover a matching Project or preview creation from only the owner and repository:

```powershell
python scripts/backlog.py init-plan `
  --owner aegolius-labs `
  --repository your-repository `
  --output .agentic-backlog/cache/bootstrap-plan.json
python scripts/backlog.py init-apply `
  --plan .agentic-backlog/cache/bootstrap-plan.json `
  --confirm <reviewed-digest> `
  --scaffold-plan .agentic-backlog/cache/scaffold-plan.json
```

Add `--project-title TITLE` or `--project-number N` to select explicitly. Ambiguous exact matches stop without mutation. `init-apply` records the resulting Project number in the manifest and refreshes GitHub before proposing scaffold changes. If a known Project number already exists, the legacy local-only `init` command remains available.

Validate and inspect local backlog data without contacting GitHub:

```powershell
python scripts/backlog.py validate
python scripts/backlog.py summary
python scripts/backlog.py prioritize --limit 10
python scripts/backlog.py next
python scripts/backlog.py sprint-plan --capacity 20
```

Preview GitHub Project scaffolding, then apply only the exact reviewed digest:

```powershell
python scripts/backlog.py scaffold-snapshot --output .agentic-backlog/cache/scaffold.json
python scripts/backlog.py scaffold-plan `
  --snapshot .agentic-backlog/cache/scaffold.json `
  --output .agentic-backlog/cache/scaffold-plan.json
python scripts/backlog.py scaffold-apply `
  --plan .agentic-backlog/cache/scaffold-plan.json `
  --confirm <reviewed-digest>
```

Resolve or safely extend the iteration schedule, then plan only against refreshed Project state:

```powershell
python scripts/backlog.py iteration-plan `
  --snapshot .agentic-backlog/cache/scaffold.json `
  --target @next `
  --as-of 2026-08-27 `
  --output .agentic-backlog/cache/iteration-plan.json
python scripts/backlog.py iteration-apply `
  --plan .agentic-backlog/cache/iteration-plan.json `
  --confirm <reviewed-digest>
python scripts/backlog.py scaffold-snapshot --output .agentic-backlog/cache/scaffold.json
python scripts/backlog.py sprint-plan `
  --capacity 20 `
  --sprint @next `
  --snapshot .agentic-backlog/cache/scaffold.json
```

`sprint-plan` writes nothing. Commit its items with a sync plan that moves them,
one pair of flags per item; GitHub owns Status and Sprint once it tracks an
item, so editing them in the manifest plans nothing:

```powershell
python scripts/backlog.py sync-plan `
  --transition-sprint STORY-0001="Sprint 4" `
  --transition STORY-0001=Planned `
  --output .agentic-backlog/cache/sync-plan.json
```

Iteration updates send every existing sprint, completed ones included, with its ID so items keep their sprint, and require a post-apply refresh to verify GitHub-owned IDs before work can be assigned. Completed, overlapping, duplicate, gapped, or ambiguous targets fail before mutation.

Use the same workflow for issues and Project items:

```powershell
python scripts/backlog.py snapshot --output .agentic-backlog/cache/remote.json
python scripts/backlog.py sync-plan `
  --snapshot .agentic-backlog/cache/remote.json `
  --output .agentic-backlog/cache/sync-plan.json
python scripts/backlog.py sync-apply `
  --plan .agentic-backlog/cache/sync-plan.json `
  --confirm <reviewed-digest>
```

A sync plan made solely of Priority field updates reports `priority_only: true`
and may be applied without `--confirm`: the kit derives Priority, GitHub cannot,
and the owner pre-authorized that housekeeping. Every other plan needs the
reviewed digest.

Apply commands do not trust saved snapshots. They refresh GitHub, rebuild the
plan against the current validated manifest, and abort before the first write
unless its digest still matches the reviewed plan. Plans bind normalized local
and remote fingerprints and per-action preconditions. Receipts are updated
atomically after every action, so an interrupted run records its completed
prefix; refresh and create a new reviewed plan to resume safely.

The skills capability-check the host GitHub integration/MCP before using it. The launcher uses an authenticated `gh` session when selected, while `GH_TOKEN` or `GITHUB_TOKEN` enables the equally native direct GraphQL/REST route. Every route must produce the same canonical snapshots, plans, digests, and receipts; an incomplete MCP surface is reported explicitly, and write transports are never silently mixed within an apply. Project creation/linking needs Projects write access on the owner and repository Contents access; issue reconciliation also needs repository Issues write access. GitHub documents the additional Contents requirement when `createProjectV2` links a repository in its [Projects API guide](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/using-the-api-to-manage-projects).

## Release-candidate support and limitations

Wave C validated the representative end-to-end workflow through an authenticated
GitHub CLI session and through direct GraphQL/REST. These are peer, supported
transports over the same plan, digest, apply, receipt, and refresh contract; the
direct API route is not a reduced fallback. A Codex GitHub integration/GitHub
MCP is supported only when capability preflight proves every operation and
identity required by the plan, including repositories, Projects, fields, views,
iterations, hierarchy, dependencies, issue types, and rate limits. The
installed generic GitHub MCP evaluated in Wave C exposed repository reads and
labels, but not that complete surface, so it failed closed before any write.

GitHub organizations do not all expose the same native issue types, and personal
accounts have none. If the
canonical `Story` type is unavailable, native-type mode stops at preflight and
the kit uses the explicit label-fallback mode instead: each managed issue gets
its corresponding `type:<lowercase>` label (for example, `type:story`) while
unrelated labels are preserved.

Project view reconciliation can update layout, filters, and ordered visible
fields. Drift in horizontal/vertical grouping or sorting fails closed because
the current GitHub view-update input cannot safely change those settings; fix
the view in GitHub, refresh, and re-plan. The kit never deletes and recreates a
same-name view. Project membership can also be eventually consistent: a
post-apply refresh may temporarily show residual additions. The snapshot asks
any managed issue the Project item list omits for its own membership before
reporting it absent, which removes the most common case, and `sync-apply`
re-reads residuals that repeat its own writes for up to `--verify-window`
seconds before reporting drift in the receipt. Do not replay the
old plan; refresh and re-plan after propagation. Wave C's direct-API run
converged on a later read-only refresh.

Synchronization creates or updates managed issues, Project membership and
fields, parent relationships, and missing dependencies. It does not delete issues
or archive Project items. It removes a parent or dependency link only when both
ends are manifest items and the manifest no longer declares the link; each
removal carries a `restore` record naming the action and issue numbers that put
it back (S-R10-3). Links to issues outside the manifest are never removed. The one closure it proposes is a parent whose children are all closed on
GitHub: `issue.close_parent` closes it as completed and marks it Done, through the
ordinary confirmed plan, bound to each child's observed state (S-R10-2). It never
closes an issue because the manifest no longer lists it. Disposable evaluation cleanup
is a separate, explicitly confirmed destructive operation. The current
manifest models one repository and one Project; cross-repository
backlogs are outside this release.

The evidence and command-level limits are recorded in
[docs/validation.md](docs/validation.md),
[docs/release-checklist.md](docs/release-checklist.md), and the redacted
[Wave C capability record](evals/live_github/capability-gap.wave-c-r02.json).

## Plugin UX

The plugin contains six focused skills:

- `$backlog-init` initializes the manifest and scaffolds the GitHub Project.
- `$backlog-adopt` takes a repository's existing issues under management, optionally proposing the structure GitHub already records.
- `$backlog-ingest` turns ideas or requests into one validated backlog item at a time.
- `$backlog-prioritize` ranks work, selects the next executable item with the reasons it passed others over, and projects the backlog as a Gantt chart.
- `$backlog-sprint-plan` creates a dependency-safe capacity plan.
- `$backlog-sync-github` previews, validates, applies, and verifies GitHub reconciliation.
- `$report-aegolius-bug` files a defect in the kit itself with its maintainers, once you have allowed it. See [bug reports from agents](https://github.com/aegolius-labs/.github/blob/main/docs/bug-reports.md).

The kit needs a coding workspace because it relies on local deterministic scripts, but no host is primary: every host runs the same `skills/` and engine, and support for another provider is welcome as a pull request that adds a thin manifest. For the Codex side, see the [OpenAI plugin architecture](https://developers.openai.com/plugins/concepts/plugins).

## Development

Run the complete test suite without installing dependencies:

```powershell
python -c "import sys, unittest; sys.path.insert(0, 'src'); suite=unittest.defaultTestLoader.discover('tests'); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())"
```

See [docs/handoff.md](docs/handoff.md) for how to pick this repository up, [docs/roadmap-gantt.md](docs/roadmap-gantt.md) for the current generated schedule projection, [ROADMAP.md](ROADMAP.md) for delivery status and [docs/architecture.md](docs/architecture.md) for the source-of-truth and synchronization design.
The deterministic payload benchmark and its byte/token budgets are documented in [docs/benchmarks.md](docs/benchmarks.md).
Opt-in usage evidence (off unless a project runs `usage enable`) is described in [docs/usage-evidence.md](docs/usage-evidence.md).
Release-candidate Windows and local Linux/WSL validation evidence is recorded in [docs/validation.md](docs/validation.md).
The offline preparation and evidence contract for disposable live GitHub testing are documented in [evals/live_github/README.md](evals/live_github/README.md).

Pushes to protected `main` use the versioned Aegolius Labs reusable
Conventional Release workflow. Release-bearing Conventional Commits compute the
next semantic version centrally, pass repository-specific package and plugin
preflight checks, create the tag and GitHub Release, and attach only the
validated wheel and source distribution. See [docs/release.md](docs/release.md)
for the exact contract.

## License

Agentic Backlog Kit is source-available under the [PolyForm Noncommercial License 1.0.0](LICENSE.md). Personal and other noncommercial uses permitted by that license are free. Any use in or for for-profit operations requires a separate paid license from Aegolius Labs; see [COMMERCIAL.md](COMMERCIAL.md).

Because commercial use is restricted, this is not an OSI-approved open-source license. See [docs/source-extraction.md](docs/source-extraction.md) for the clean adaptation boundary from the separately licensed source project reviewed during discovery.
