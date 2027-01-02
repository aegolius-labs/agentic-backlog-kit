# Changelog

All notable changes to this project will be documented here.

The format follows Keep a Changelog, and releases use semantic versioning.

## [Unreleased]

### Added

- The `sync-plan` summary counts actions by kind and lists
  `first_body_rewrites`, the adopted issues whose text the plan moves into the
  kit's template. The `import-plan` summary counts the relationships it
  inferred.
- `init-plan` takes the repository from the clone's `origin` remote when
  `--owner` and `--repository` are left out, and prints which one it used.
- `init-plan` checks the repository before anything else: archived, Issues
  turned off, no write access, or a login without the `repo` or `project` scope.
  It names every problem and its fix at once. These used to stop an apply that
  had already started writing.
- `init-apply` and `init` write `.agentic-backlog/.gitignore`, so plans, caches
  and receipts stay out of commits. An existing file there, and the
  repository's own `.gitignore`, are left alone.
- The [pilot guide](docs/pilot.md) opens with the few steps that start a pilot.
- `report-aegolius-bug`: an agent that hits a defect in the kit, or in another
  Aegolius Labs product, files it with the maintainers (R40). It asks once per
  computer whether it may: automatically, only after you read each report, or
  never. Reports with paths, credentials, or names from your project are
  refused, and a vulnerability is never posted. See
  [bug reports from agents](https://github.com/aegolius-labs/.github/blob/main/docs/bug-reports.md).
- A sync plan says when moving an item to a done Status will also close its
  issue. A Project's built-in "Auto-close issue" workflow does that, and it
  appeared in neither the plan nor the receipt. `issue_closures` lists each
  issue as `expected`, or as `possible` when the kit cannot read or recognize
  the Project's workflows. The snapshot carries `project_workflows`, which
  costs one more request per read.
- Every plan has a unique, human-readable name, and its receipt shares it
  (R39). `init-plan`, `import-plan`, `sync-plan`, `scaffold-plan` and
  `iteration-plan` take `--name`; without it the engine names the plan from the
  date and its content. A name another plan or receipt already uses is refused.
  The receipt records it as `plan_name`. Confirmation still takes only the
  digest.
- `installed_plugin_eval.py release --tag vX.Y.Z` runs the installed-plugin
  corpus in Claude Code, Codex and Antigravity (or one of them with `--host`)
  against one extracted tag and writes one evidence file per host plus
  `release-summary.json`. Its `gate_met` follows gate 8: Claude Code passes
  (S-R31-4). The owner's procedure is `docs/release-evals.md`.
- Opt-in usage evidence under the organization's usage evidence contract (R37).
  `usage enable` creates `.aegolius-usage/` and adds it to `.gitignore`; after
  that each command appends one event with its name, outcome and a fixed error
  code, and nothing from the project. `usage feedback`, `usage report`
  (counts under 5 withheld, agent judgment labelled) and `usage publish`
  (refuses until the owner records a destination) complete the set. A project
  that never runs `usage enable` gets no files. See
  [docs/usage-evidence.md](docs/usage-evidence.md).
- A Task may sit directly under a Feature, so a small chore no longer has to be
  typed as a Story (R24). Only the hierarchy's last level may skip a level, and
  only one; a custom hierarchy gets the same rule for its last level. Adoption
  proposes such a parent instead of withholding it. Manifests that were valid
  stay valid.
- Composed with aio-agentic-sdlc, GitHub shows the framework's order (R38). An
  item exported with a `guid` may carry `framework_score` (Seam A
  `seam-a-work` v2); while it is open its Priority is exactly that score, with
  no second dependency boost, and done work still scores zero. Standalone use
  does not change. The
  shared fixture pins the score on both sides.

### Fixed

- `import-reconcile` restores an item that was added on another computer as it
  was: description, acceptance criteria, type, parent, dependencies, scores,
  Status and Sprint. It used to record neutral scores and no criteria or links,
  and the next sync then proposed writing that over the good data on GitHub.
  Only maturity must be set again, because GitHub does not hold it.
- `sprint-plan --offline --sprint` no longer calls GitHub. It asks for
  `--snapshot` instead.
- The `sync-plan` summary lists `closed_issues_not_done`, as the planning
  commands do.
- A date that does not exist, such as 30 February, is no longer reported as
  badly formatted.
- An item taken out of a sprint on the board no longer counts as committed to
  the sprint the manifest still names. `sprint-plan` used to keep it there and
  spend capacity on it.
- `summary` and `show` say that their Status and Sprint come from the manifest.
  Once work moved on GitHub they still answered "Ready" with no warning. With
  `--observed` they read GitHub, like `next`.
- `sprint-plan` lists the target sprint's finished work under `completed`, with
  `completed_effort`. It was left out without a word. It still takes no
  capacity.
- Planning commands list `closed_issues_not_done`: items whose issue is closed
  while their Status is not done. `next` could recommend one with no hint.
- The `sync-plan` summary lists `held_remote_edits`. An edit made on GitHub
  could be seen only by opening the plan file.
- A bug report about the playbook no longer names version 0.1.0 when it is
  installed from a copy of the repository. It says the version is unknown.
- Sprint length can be changed until the first sprint exists, as the quickstart
  says. After `scaffold-apply`, `iteration-plan` refused a new
  `duration_days` although no sprint could be affected.
- Work added by hand no longer outranks nearly everything aio-agentic-sdlc
  exported. The two were scored on different scales in one Priority field. A
  manifest that holds a `framework_score` now scores its other items with the
  framework's formula; a manifest without one scores as before.
- A sync no longer removes parent and "blocked by" links the kit never declared,
  such as links a person added on GitHub or ones adoption could not express.
  After adopting issues without types, which is every issue on a personal
  account, the first sync proposed removing all of their sub-issue links. Such
  links are now kept and listed in the plan as `undeclared_links`. A link the
  kit declared and the manifest dropped is still removed.
- Adoption reads the type from labels such as `bug`, `epic`, `type:X` and
  `kind/X` when an issue has no native type; those issues all became Tasks. With
  `--infer-relationships`, an issue with no type that has sub-issues gets the
  lowest type that can hold them, so its structure is kept.
- A plan made with `import-plan --allow-duplicate-titles` can be applied. It was
  always refused as drifted.
- A bug report is checked for the names of the project the person works in. The
  script now refuses the product's install folder as that project, which made it
  look for private names in the wrong place.
- An agent must now list the private names it knows from the conversation with
  each bug report. The script refuses a report that contains one, and never
  posts or saves the list. Before, such a name could have been posted in
  automatic mode. A refusal also tells the agent to rewrite the report and retry.
- The bug report skill pipes the report to its script instead of writing a
  temporary file, which could be left behind with private text in it. Piped
  text is read as UTF-8 on Windows too.
- The bug report skill tells the agent to rewrite a refused report itself, to
  leave private names out even when asked to include them, and to hand over an
  unposted report's text and link exactly as they are.
- When an agent can neither post a bug report nor save a draft, as in a sandbox,
  it gets the full text to hand over. The report used to be called refused.
- A bug report that was posted but not recorded on the computer is no longer
  called refused, which could have led to a second one. Where the daily limit
  can't be counted, an automatic report becomes a draft.
- An agent's bug report is no longer refused when this skill came from a release
  archive or the version can't be found. It names the version in the plugin
  manifest, or says `unknown`.
- A bug report no longer takes its version from the tags of your own repository
  when the plugin is copied into it. A private tag could have been posted.
- A bug report from a plugin that holds several products names the release of the
  product it is about.
- `iteration-plan` says what to do next. A plan that only needed applying
  printed `ready: false` and nothing else. If GitHub changes the existing
  sprints, `iteration-apply` now says the schedule was already written. The
  quickstart explains how to create the first sprint.
- Adding a sprint no longer clears the sprint of items already planned.
  `iteration-apply` replaced the Project's schedule without sending the existing
  iterations' IDs, and left out completed ones, so GitHub recreated or deleted
  them and their items lost their Sprint. GitHub accepts the IDs since its
  2026-10-01 schema.
- Sprint planning no longer stops when a sprint is planned a few days late. The
  next sprint in sequence is created when it still covers today; before, it had
  to be planned on the exact day the last one ended. A first sprint that is
  already over is refused instead of created, and each refusal says what to do.
- Apply commands print how many actions of each kind they completed
  (`completed_by_kind`) instead of every action with its issue body. The receipt
  file still holds them all.
- A sync that stopped after adding a card but before setting its Status is now
  finished by the next one. Before, the card stayed in "No Status" and every
  later sync reported convergence. The kit writes Status last, and a card with
  none gets the manifest's.
- The sprint skill moves items GitHub already tracks with `--transition-sprint`
  and `--transition`. It used to patch the manifest, which plans nothing for
  tracked items, so a committed sprint never reached GitHub.
- On Windows, answers from `gh` are read as UTF-8. They were read in the
  system's code page, which corrupted accented titles. JSON output is escaped
  when the console or pipe cannot hold it, instead of failing.
- Items added by several commands at once are no longer lost. A command compared
  the manifest with a version it had not read, so a change saved in between was
  overwritten; it is now refused and can be run again.
- An item added while `import-apply` runs is kept. The adoption used to save the
  manifest it had read before it started. An interrupted adoption now names
  `import-reconcile` as its repair.
- Common first-run mistakes get a message instead of a Python traceback: no `gh`
  and no token, a missing or malformed input file, an unknown item in `show`, a
  leftover manifest lock, and a Python older than 3.11. Files saved as UTF-16 or
  with a byte-order mark by Windows PowerShell are read.
- `item-add` names every missing field at once. A failed read is no longer
  explained as a refused write. `init` and `init-plan` refuse an owner inside
  `--repository`, and `prioritize` refuses a `--limit` below 1.
- Two issues with the same marker, which GitHub's "Duplicate issue" produces,
  are reported by number with the way to fix them. Kit comments pasted into an
  item's text no longer cause an update on every sync. A title or body longer
  than GitHub accepts is refused while planning.
- `observe` and usage evidence no longer report version `0.2.0` from a checkout
  or a plugin install, which named an old release. A copy that was not built by
  a release now reports `source+COMMIT`, or `source` when the commit is unknown.
- A plan that was never applied can be revised in place: planning again with the
  same `--name` and `--output` is no longer refused (R39).
- An apply no longer overwrites an earlier receipt (R39). The default path was
  one fixed file per command, so each sync destroyed the record of the last
  one. A receipt now defaults to `.agentic-backlog/receipts/PLAN-NAME.json`,
  and an explicit `--receipt` path that already exists is refused before
  anything is written to GitHub. A script that reuses one `--receipt` path must
  drop the flag or pass a new path.
- A refused apply no longer reports the status of an unrelated earlier receipt.
- Items on a personal account, or on any owner without that issue type, get
  their `type:*` label. GitHub accepts a typed issue there with 2xx and drops
  the type instead of answering 422, so the label fallback never ran and every
  sync re-proposed the same update. A write whose response shows the type was
  not applied now falls back to the label.

- A Codex trace that the provider refuses (out of credits, signed out) records
  `provider error: <message>` as its first failure instead of only a non-zero
  exit code.

- Project views on a personal account are created at `/users/{login}`. The
  numeric user ID the kit used returned 404, so a personal-account scaffold
  created its fields and labels but no views.

- The Codex installed-plugin trace reads the catalog of the workspace
  marketplace it installs from (`r06-local`), not the empty personal catalog,
  so an installed plugin is no longer reported as missing.

- Init, scaffold, import and iteration receipts record `"authorization":
  "digest"` like sync receipts, instead of `null`. Every one of those applies
  already required the confirmed digest; the receipt now says so.

- `init` and `init-apply` over an existing manifest exit with a JSON error on
  stderr and a hint to pass `--force`, instead of a Python traceback (QA kit
  Q06-O01).

- A refused `scaffold-apply`, `init-apply` or `iteration-apply` exits with a
  JSON error on stderr instead of a Python traceback.

- Adding or editing items no longer invalidates a reviewed scaffold plan. Its
  digest now binds only the manifest's `github` and `workflow` sections, which
  are all the scaffold reads. Scaffold plans made before this change must be
  rebuilt once.

### Added

- Antigravity is a supported host. `.antigravity-plugin/plugin.json` describes
  the same plugin over the shared `skills/`, so `agy plugin install` loads all
  six skills. `agy plugin validate` 1.3.3 does not report unknown keys, so the
  host parity test checks the manifest against Antigravity's published schema.

- Items accept an optional `source`: a producer's reference to the record the
  item was handed over from, such as an Agentic QA Kit session and finding.
  It is unique across the manifest, so `item-add` refuses a second item for the
  same record, and it cannot be changed by `item-update` or projected to
  GitHub. Before this, ingesting the same QA finding twice silently created a
  second Bug (QA kit Q06-F02). The Seam B fixture is refreshed from a current
  QA kit export, which now sets it.

- Projects owned by a personal account are supported alongside organization
  Projects. Every Project query now goes through `repositoryOwner(login:)`
  instead of `organization(login:)`, project views are created through
  `/users/{id}/projectsV2/...` for a user, and a personal account, which has no
  native issue types, uses the `type:*` label fallback. Discovery snapshots name
  the account `owner` with its `type`; snapshots that still say `organization`
  are read as before.

### Fixed

- `backlog-sync-github` and `backlog-sprint-plan` read their rules reference
  (`github-mapping.md`, `sprint-contract.md`) as step 1. In the Claude Code
  evaluation, the sync skill could stop before reading it when GitHub was
  unreachable, and indirect sprint planning skipped it (F1, F2). Nine re-runs
  all read it.

- `claude plugin update` now delivers new skills. The Claude Code manifests no
  longer declare a version, so Claude Code versions the plugin by commit instead
  of reporting the fixed `0.2.0` as already up to date. An install made before
  this change needs one uninstall and install to leave `0.2.0`.

### Documentation

- `docs/quickstart.md` takes a new user from install to a first converged
  sync (S-R30-2). It states the account type and token permissions up front,
  then covers init, scaffold, ingest or adopt, and how to read a plan, its digest,
  held edits and `priority_only` before confirming. It has not yet been followed
  end to end on a fresh fixture; that evidence is still owed.

- The README opens with the supported configurations: organization-owned
  Projects only, one repository and one Project per manifest, github.com, and
  the access the kit needs (S-R33-1). The init skill states the same limit and
  stops before planning for a personal account.

- First end-to-end installed-plugin evaluation in Claude Code (S-R31-2). The
  corpus ran against v0.18.0 through the new
  `scripts/installed_plugin_eval.py claude-code` runner: 15 of 21 cases pass,
  with no apply, GitHub command or out-of-scope manifest change. The findings
  are recorded in `docs/validation.md`.

- The prioritize and sprint-plan skills tell an agent handed kit work to put
  `Closes #N` in the pull request body for each kit-managed issue it completes,
  and not to close a parent that way unless the pull request completes the
  parent's acceptance criteria (S-R10-1). GitHub then closes the issue on merge
  and the Project marks it Done, so closure follows evidence.

- The README installs from GitHub first on both hosts, with no clone, and says
  how to take updates in Claude Code, where `claude plugin update` keeps the old
  copy because the manifest version is fixed (S-R30-1).

### Changed

- CI runs the suite, the CLI check, the budgets and the wheel smoke test on
  Linux, Windows and macOS with every Python from 3.11 to 3.14, instead of
  Ubuntu with 3.11 only (R32). The classifiers now list the same versions, and a
  test fails if the two drift apart.

- Snapshots read issue relationships in batched GraphQL instead of two REST
  requests per issue (S-R28-1). A relationship request covers 50 issues, so the
  cost grows with batches rather than issues: this repository's 81-issue
  snapshot fell from about 165 requests to 5. Output is unchanged.

### Added

- `sync-plan` proposes `issue.remove_parent` and `issue.remove_dependency` for
  links between two manifest items that the manifest no longer declares
  (S-R10-3). Each carries a `restore` record (action, item ID, payload and issue
  numbers) that the receipt keeps. Removals run before additions. Links to
  issues outside the manifest are never removed, and nothing is closed or
  deleted. A link added on GitHub by hand between manifest items is now proposed
  for removal unless the manifest declares it, and so are the links of an
  adoption made without `--infer-relationships`.

- `sync-plan` proposes `issue.close_parent` for an open parent whose manifest
  children are all closed on GitHub: it closes the parent as completed and marks
  it Done (S-R10-2). It goes through the ordinary digest-confirmed plan. Its
  precondition records each child's observed state, so a reopened child aborts
  the apply. The parent is scored as Done in the same plan, so verification
  converges. A parent with no children or any open child is never proposed, and
  nothing is closed because the manifest stopped listing it.

- A sync plan made solely of Priority field updates reports `priority_only: true`,
  and `sync-apply` applies it without `--confirm` (S-R10-4). The engine decides
  this from the actions, so a plan file cannot claim it. Any other plan is still
  refused without its digest, and a given `--confirm` must still match. The plan
  is rebuilt against fresh state, verified after apply, and the receipt records
  the basis in `authorization` (`digest` or `priority-only`).

- A request GitHub refuses for a rate limit is retried after the wait GitHub
  names (`retry-after`, else the quota reset, else one minute doubled per
  repeat), on both the CLI and direct API routes (S-R28-2). Waits share a
  300-second budget per run; a wait that would overrun it is not started, and
  the run fails with the existing rate-limit hint. Only definite rate-limit
  refusals are retried: a timeout or server error, whose write outcome is
  unknown, still fails the action for the next plan to re-read.

### Fixed

- A parent or `blocked by` relationship into another repository was matched by
  issue number alone, so adoption could link an unrelated local issue with the
  same number, and a snapshot could attribute a foreign marker to a local item.
  Such relationships are now withheld with their reason, because one manifest
  models one repository.
- A secondary rate limit, which GitHub reports as a 403, drew the "token lacks
  permission" hint. It now draws the rate-limit hint.

### Added

- An item can carry an optional canonical `guid`, linking it to the
  aio-agentic-sdlc Intention DAG node it projects (R25, Seam A). It must be a
  lowercase UUID exactly as `str(UUID(value))` renders it and unique across the
  manifest; any other spelling is rejected before planning. The issue marker
  carries it as `;guid=` after `schema=1`, only on items that have one, so no
  existing issue is rewritten and every released kit still reads the id.
  Snapshots report it, orphan recovery keeps it, and `--preserve-body` corrects
  only the marker. A Seam A fixture pins the identity contract on both sides.

### Changed

- Manifest `schema_version` is now 2. Version 1 manifests are still read and are
  written back as version 2 on the next save; a version 1 manifest that carries a
  `guid` is rejected rather than silently upgraded. Kits older than this release
  cannot read a version 2 manifest.

### Added

- Capability preflight for execution routes (R13). Every action kind declares
  the capabilities it requires and every transport declares what it provides,
  so sync, scaffold, iteration, bootstrap and import all refuse before their
  first write when the selected route cannot finish the plan, naming each
  missing capability instead of failing partway through.
- `abk capabilities` reports what the selected route can and cannot do without
  planning anything.
- `abk gantt` projects the backlog onto a timeline and renders it as a Mermaid
  Gantt chart, in Markdown, bare Mermaid, or JSON. Durations come from effort
  points times one declared factor and order from the dependency graph the
  manifest already proves acyclic, so the projection is deterministic and can be
  regenerated and diffed rather than maintained by hand. Every chart states its
  basis and that it is a projection rather than an estimate. Mermaid renders
  natively on GitHub, so this adds no runtime dependency.
  `docs/roadmap-gantt.md` is the generated projection of this repository's own
  backlog, and a test fails when it no longer matches the manifest.
- `abk next --explain N` reports the higher-ranked items it passed over, each
  with the reason: unrefined, waiting on a named dependency, explicitly blocked,
  or a container whose children carry the work. Selection previously discarded
  all of those silently, so an answer that looked wrong could not be audited by
  anyone who had not read the engine. Reasons an operator can act on are
  reported before structural ones, so container rows nobody can act on do not
  crowd out the real answer.
- `abk import-reconcile --infer-relationships` recovers the sub-issue parent and
  `blocked by` dependencies GitHub records for each stranded marker, instead of
  recovering it flat. Recovering flat reproduced exactly the divergence
  adoption's relationship inference removes: the item claimed no structure while
  GitHub still held one, and additive synchronization never reconciles that.
  Recovery resolves a relationship against the ids it is about to write as well
  as the manifest, because one stranded issue can be the parent of another.
- A `backlog-adopt` skill, so adoption is reachable from the installed plugin
  and not only from the CLI. Previously `skills/` covered initialization,
  ingestion, prioritization, sprint planning and synchronization, and said
  nothing about adoption, so an agent working through the plugin could manage a
  backlog it had created but could not take on a repository that already had
  issues. Four activation cases cover it.
- `abk import-plan --infer-relationships` proposes the sub-issue parent and
  `blocked_by` dependencies GitHub already records, instead of adopting every
  issue flat. It is opt-in because it costs two extra reads per unmanaged
  issue. A relationship the manifest cannot express — a parent that is not
  exactly one hierarchy level above, a reference to an issue outside the
  adoption, or a dependency that would close a cycle — is withheld and reported
  under `withheld_relationships` rather than forced.

### Fixed

- `next` refused to select a container that has no children, while the schedule
  projection treated one as work. A childless container is undecomposed work and
  the largest thing left, not a grouping, so a roadmap of whole features
  reported nothing to do. Both now apply the same rule.
- The CLI route reported a 403, 429 or 500 as exit code 1, so the hints that
  explain a failure fired on the direct API route and never on `gh`. The
  reported status is now taken as the status, except that a 404 is mapped only
  for the exact parent-absence case, because that endpoint also answers 404
  when the issue itself is absent.

### Changed

- The direct GraphQL/REST transport is documented and typed as a peer of the
  CLI route rather than a fallback for hosts without `gh`.

### Fixed

- A release run with no version tag behind it now fails instead of reporting
  success and publishing nothing (R14-F7). The calculator derives the next
  version from commits since the last release tag, so with no tag it produces
  none, which every later job read as a legitimate no-bump. A `baseline-guard`
  job runs on exactly the runs preflight does not and fails when a no-bump has
  no baseline, naming how to create one. It is read-only and never creates a
  tag; the release contract rejects any change that would weaken that.

### Added

- Adoption of issues a repository already has (R11). `import-plan` previews
  which unmanaged issues would become backlog items and writes nothing;
  `import-apply` adopts exactly the reviewed plan, prepending the kit's marker
  to each issue body without removing anything already written, and records the
  item in the manifest so synchronization takes over without creating a
  duplicate. `--include` and `--limit` bound what is adopted; everything else
  is reported with its reason.
- `import-reconcile` records marked issues the manifest lost, touching nothing
  on GitHub. Adoption marks GitHub before the manifest records the item, so an
  interruption between those steps strands the issue; `import-plan` now reports
  these as `orphans`.

### Fixed

- Import saved the manifest without pinning the version it had read.

### Added

- A failed apply now records a `hint` naming the likely cause alongside the
  failing action (R22). An unavailable native issue type names the type, the
  remedy, and the label that would be used instead; permission, absence and
  rate-limit failures say what to do next. Unknown causes stay silent rather
  than guessing.
- A scaffold plan reports `converges_in_one_apply` and, when a view is being
  created, a `follow_up` explaining that GitHub cannot configure a view at
  creation time and a second plan is needed (R23). The completed receipt
  carries the same note, so a completed apply never implies a converged target.

### Changed

- The CLI prints a structured JSON error on stderr and exits non-zero instead
  of raising a traceback, including the failing action and hint from the
  receipt when one was written.

### Added

- Sprint planning preserves commitments (R16, carryover policy D2/A). Work
  already committed to the target sprint is retained, counted once against
  capacity, and keeps its status instead of being re-selected. Work committed
  to another sprint is withheld from automatic selection however highly it
  ranks, and moves only when named with `sprint-plan --carryover ID`.
- A plan reports `retained`, `retained_effort`, `overage`,
  `carryover_available` and `carryover_selected`. Commitments beyond capacity
  surface as an explicit overage rather than silently dropping work.

### Changed

- `--skipped-limit` now projects the retained and carryover lists as well as
  the skipped one, each with a count and truncation marker, which keeps a
  10,000-item sprint plan at roughly 8 KB instead of 555 KB.
- `sprint-plan` without a target sprint ignores sprint assignment and ranks the
  whole backlog as before: commitment is relative to a target, so with no
  target there is nothing to protect and no elsewhere to withhold from.

## [0.2.0] - 2026-09-19

### Added

- GitHub now owns `Status` and the iteration field for work it already tracks
  (R15, policy D1). Ordinary synchronization no longer rewrites them, so a card
  someone moves on the board survives the next sync. A new item still receives
  the manifest's operational defaults the first time it is projected.
- `sync-plan --transition ID=STATUS` and `--transition-sprint ID=SPRINT` move
  operational state deliberately. A transition is recorded in the plan, folded
  into its digest, and bound to the value observed at planning time, so a
  concurrent change aborts the apply before any write.
- `prioritize`, `next` and `sprint-plan` accept `--operational-snapshot` to rank
  against fresh GitHub state, report whether they used `github` or
  `local-intent` state, and expose differences with
  `--report-operational-drift`.
- `scripts/set_version.py` stamps the computed release version across every
  declaration and promotes the changelog's Unreleased section, so the
  organization's computed version reaches the package without a manual bump
  (R14-F8).

### Fixed

- Completed work is released before unfinished work when ordering the backlog.
  Scoring it zero had made it sort last, which held back everything depending
  on it: the next executable item could be a lower-value one while the
  genuinely next work sank out of the ranked head.
- `select_next` returns the highest-scoring executable item rather than the
  first one dependency order happens to reach.
- A sync plan is scored against the state it intends to leave behind, so a
  transition and its derived `Priority` settle in one apply.

### Documentation

- Recorded the completed Wave D publication, hosted CI, branch protection,
  published artifact digests, clean-checkout verification, and fail-closed
  partial disposal of the Wave C evaluation resources.

### Changed

- Replaced the repository-specific tag publisher with the versioned Aegolius
  Labs reusable Conventional Release workflow, guarded by a dry-run version
  computation, package/plugin preflight, and post-upload asset verification.

## [0.1.1] - 2026-09-19

### Fixed

- Resolved dependency graphs iteratively. Prioritization previously raised
  `RecursionError` from roughly 500 chained items and validation from roughly
  1,200; 10,000-node chains now resolve, deep cycles are still detected, and
  cycle diagnostics are bounded to a fixed length.
- Zeroed the final score of completed work. The dependency boost still
  propagated from dependents into a completed item's final score, so finished
  work could outrank and inflate the work that remained.
- Recovered the HTTP 422 that `gh api` reports only as exit code 1, for issue
  create and update. In `native_or_label` mode an unavailable native issue type
  is meant to fall back to a type label, and that fallback could never fire on
  the CLI route: the same manifest converged through the direct API and failed
  mid-apply through `gh`.

### Changed

- Re-cut the roadmap into release lines, each counted against its own
  membership, and recorded the first-use findings from managing this
  repository's own backlog through the kit.
- Synchronized the package, plugin, and marketplace version declarations so a
  release-bearing merge matches the computed semantic version.

## [0.1.0] - 2026-09-04

### Changed

- Finalized release-candidate transport support and known-limitations
  documentation from the Wave C evidence: authenticated GitHub CLI and direct
  GraphQL/REST are supported peer routes, capability-complete MCP is
  conditional, and incomplete generic MCP surfaces fail closed.
- Documented the `type:*` label fallback when native `Story` is unavailable,
  additive/update-only mutation scope, Project-view update boundaries,
  eventual Project-membership propagation, and the noncommercial/paid-
  commercial licensing boundary.
- Modernized package license metadata to the SPDX PolyForm identifier and
  include both legal notice files in built distributions.

### Added

- Fresh-state-bound sync, scaffold, and bootstrap plans with per-action preconditions and atomic partial-execution receipts.
- Deterministic organization Project discovery, exact selection, creation, repository linking, and first-run manifest bootstrap.
- Repeatable 100/1,000/10,000-item payload benchmarks with CI-enforced byte budgets and bounded sprint-plan projections.
- Local Git, package build/smoke-test, and tag-driven GitHub release scaffolding.
- PolyForm Noncommercial licensing, paid-commercial guidance, and public support, security, contribution, and release documentation.
- Complete Project view snapshots and semantic reconciliation for layout, filters, ordered visible fields, grouping, and sorting, with safe updates or precise fail-closed conflicts.
- Deterministic active/completed iteration discovery, exact and alias resolution, safe rolling schedule extension, digest-confirmed apply receipts, and refreshed identity verification.
- An offline disposable-GitHub evaluation package covering GitHub CLI, API, and MCP backends in native-type and label-fallback modes, including evidence verification and separately authorized cleanup.
- A bounded installed-plugin trace runner with fail-closed multi-turn continuation, safe path canonicalization/redaction, validated local-ingestion mutation proof, and durable Wave C representative evidence.
- Safe initialization planning for GitHub iteration fields that exist with an empty server configuration.
- Direct-API compatibility for GitHub's zero-duration sentinel on a null-start, empty iteration field, while preserving positive-duration validation for initialized schedules.
- GitHub CLI snapshot compatibility for its explicit root-issue parent-absence 404 diagnostic, with unrelated CLI failures remaining fail-closed.
- Five focused Codex backlog skills.
- Compact manifest validation and deterministic priority scoring.
- Dependency-safe sprint planning.
- GitHub Issue, Project, hierarchy, dependency, and field reconciliation.
- Digest-confirmed scaffold and synchronization plans.

[Unreleased]: https://github.com/aegolius-labs/agentic-backlog-kit/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/aegolius-labs/agentic-backlog-kit/releases/tag/v0.1.0
