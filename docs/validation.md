# Release-candidate validation evidence

This record covers the final Wave C candidate checks and the Wave D `0.1.0`
publication on 2026-09-04. The tagged release commit is
`6a14b704d22e27cea693d5b764b2d2027919d939`. Approved GitHub mutations and
their safety boundaries are recorded explicitly below and in the R02
capability evidence.

## Results

| Check | Windows/tag clone | Ubuntu WSL | Hosted `ubuntu-latest` |
| --- | ---: | ---: | ---: |
| Complete test suite | 168 passed | 163 passed | 168 passed |
| CLI help | passed | passed | passed |
| R09 benchmark (`100`, `1,000`, `10,000`) | passed | passed | passed |
| Build sdist and wheel | passed | passed | passed |
| Install wheel and run `abk --help` | passed | passed | passed |

The 2026-09-04 Windows benchmark report is 9,421 bytes with SHA-256
`0c8e76542847797eda4d30c764476599cc253e1725fd339d889e83df846addf3`.
A second Windows run and the Linux run produced the same digest; it is also
identical to the 2026-08-27 baseline, and all budget failures were empty. The
compact baselines are recorded in
[benchmarks.md](benchmarks.md).

## Wave D publication evidence

- Public repository: [aegolius-labs/agentic-backlog-kit](https://github.com/aegolius-labs/agentic-backlog-kit),
  repository ID `1357618080`, node `R_kgDOUOuboA`.
- `main` and annotated tag `v0.1.0` resolve to release commit `6a14b70`.
- The exact-commit hosted [test workflow](https://github.com/aegolius-labs/agentic-backlog-kit/actions/runs/33922592690)
  completed successfully with 168 tests, package smoke testing, release
  preflight, and token-budget validation.
- `main` requires the strict `test` status context with administrator
  enforcement; force pushes and branch deletion are disabled. No pull-request
  review count was invented for the initial single-maintainer release.
- The tag-triggered [release workflow](https://github.com/aegolius-labs/agentic-backlog-kit/actions/runs/33922721178)
  completed successfully and published the non-draft, non-prerelease
  [`v0.1.0` release](https://github.com/aegolius-labs/agentic-backlog-kit/releases/tag/v0.1.0).
- A clean public clone at `v0.1.0` reproduced the release commit and passed the
  full suite, CLI, byte budgets, plugin validator, and all five skill
  validators.

The published assets were downloaded and independently passed
`release_check.py`; the wheel was installed without dependencies and reported
runtime version `0.1.0`:

| Published artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| `agentic_backlog_kit-0.1.0-py3-none-any.whl` | 60,792 | `b138e453568eb6aff899e270c0c2c0a0f4e7237bba765b59ce56189ea0b67b51` |
| `agentic_backlog_kit-0.1.0.tar.gz` | 91,917 | `79243e76f753cd9ddded307d4b2890453362c44a9a4c4d1d3d57b6f43ef07fea` |

Archive timestamps can make a local build's digest differ from the hosted
build. Release verification therefore checks exact names, metadata, version,
entry point, legal files, and source structure, and records the authoritative
published digests rather than claiming byte-for-byte reproducibility.

## Wave C GitHub capability evidence

The redacted [capability record](../evals/live_github/capability-gap.wave-c-r02.json)
captures the disposable evaluation preflight and apply results:

| Route | Result | Release interpretation |
| --- | --- | --- |
| Authenticated GitHub CLI | Label-fallback workflow converged with eight managed issues, Project memberships, relationships, fields, and a zero-action second plan | Supported native route |
| Direct GraphQL/REST | Same label-fallback convergence and zero-action second plan | Supported peer native route |
| Capability-complete Codex GitHub integration/MCP | Conditional support; capability preflight must prove the complete operation and identity surface | Supported when complete |
| Installed generic GitHub MCP | Failed preflight before writes; Projects, fields/views/iterations, hierarchy/dependencies, repository lifecycle, native issue types, and rate-limit capabilities were unavailable | Not a supported complete route |

The organization used for the evaluation did not expose the canonical native
`Story` issue type (it exposed `User Story` and `Tech Story` instead). Native
type scenarios therefore stopped at preflight; the label-fallback scenarios
used the corresponding `type:<lowercase>` labels. The direct-API synchronization
also recorded temporary residual Project-membership additions on its immediate
recheck; a later read-only refresh converged, and no old plan was replayed.

The supported mutation boundary is additive and update-only: managed issues,
Project membership and fields, parent relationships, and missing dependencies
may be created or updated. Issue deletion, relationship removal, Project-item
archival, and automatic issue closure are outside the release. Project-view
grouping and sorting drift likewise fails closed because GitHub's current view
update input cannot safely change those settings; same-name views are never
deleted and recreated.

The separately approved evaluation cleanup deleted and verified absence of GH
Project #4, then stopped on the first failed repository deletion without a
retry. The GH evaluation repository remains; the API Project #5 and repository
were untouched. Concurrent creation of the canonical public repository also
changed a protected plan precondition, so any remaining cleanup requires a new
identity-bound plan and confirmation. This partial cleanup does not affect the
preserved evaluation results or the release.

## Linux route and limits

The host is Windows. A read-only WSL probe found Ubuntu 20.04.6 LTS running
as WSL 1; Docker Desktop was stopped and its Linux daemon pipe was absent. The
distro's system interpreter is Python 3.8.10, below this package's declared
Python `>=3.11` requirement. For this validation only, the published
CPython 3.11.16 `x86_64-unknown-linux-gnu` install-only archive from the
[20260825 python-build-standalone release](https://github.com/astral-sh/python-build-standalone/releases/tag/20260825)
was downloaded to `/tmp` and verified before use:

```text
sha256:25844eb97cdc72cdc78addaad0969ce3b2133a4de54bfcfa4d57f8a6d095eaab
```

The mounted checkout was tested with commands equivalent to the Linux CI
workflow:

```sh
PYTHONPATH=src /tmp/abk-rc-python311/python/bin/python3.11 -m unittest discover -s tests -v
/tmp/abk-rc-python311/python/bin/python3.11 scripts/backlog.py --help
/tmp/abk-rc-python311/python/bin/python3.11 scripts/benchmark.py --check
/tmp/abk-rc-python311/python/bin/python3.11 -m build
/tmp/abk-rc-python311/python/bin/python3.11 -m pip install --force-reinstall dist/*.whl
/tmp/abk-rc-python311/python/bin/abk --help
```

This remains useful local Linux/WSL evidence. Wave D additionally ran the same
repository workflow on hosted `ubuntu-latest`; the successful run and branch
protection result are recorded above.


## R14 corrective implementation local evidence

Historical pre-publication checkpoint. The activation record below supersedes
its delivery status; these local test results remain historical evidence.

The corrected ABK caller pins the new shared compute/publisher workflows and
publisher source to local commit `194c01743a7a41d75c41e1434d8ca02b3702a586` in
`aegolius-labs/.github`. This commit has not yet been published. ABK's original
R14 publication Plan F is superseded; replacement Plan G proposes exact branch
pushes and draft PRs only.

Checks performed on the local corrective working tree:

- Final full ABK suite: 182 passed in 79.964 seconds; focused final
  contract/inventory suite: 14 passed.
- Shared suite: 18 passed, including actual compute-script execution with fake
  read responses, drift, draft/partial-upload recovery, foreign assets, and a
  lost publication response.
- ABK package inventory -> shared publisher fake-transport integration: passed.
- CLI help, 100/1,000/10,000-item byte budgets, build, release metadata/asset
  preflight, and a clean temporary wheel install with abk --help: passed.
- Bundled plugin validator: passed. No skills changed.
- Actual caller/callee YAML contract check using existing local PyYAML: passed.
  CI additionally fetches the pinned public shared workflow files and compares
  them with the fixtures. That remote check awaits shared commit publication.
- actionlint 1.7.12 passed on both new shared workflows, their test workflow,
  and both ABK workflows. Optional ShellCheck/Pyflakes integrations were not run.
  The official Windows archive SHA-256 was verified as
  `6e7241b51e6817ea6a047693d8e6fed13b31819c9a0dd6c5a726e1592d22f6e9`.

The local build produced a wheel of 60,995 bytes, SHA-256
`4a0458a98f408148f5dcce1a8642cf0a81109e8a9d929bb0b3bca15b0b14af9e`, and sdist of
95,168 bytes, SHA-256
`c012efa45b1168d7a2873d663ab6c154b9efc7063947dffe6712da8ca277d3a4`.
These are smoke-test artifacts, not replacements for immutable v0.1.0 assets.

Read-only GitHub checks confirmed owner-enforced immutable releases in both
repositories. ABK main remains `6a14b70` with strict test protection. Organization
main remains `c7380d9`, with a PR/code-owner approval requirement, squash-only
merge, conversation resolution, and CodeQL rules. Both proposed branches are
absent and have no open PR duplicates. No external writes occurred.

Hosted parser/CI proof, no-bump execution on main, and a separately authorized
immutable-release evaluation remain outstanding. Local fake transports and
syntax validation do not satisfy those gates. Record their exact commits and
run/release URLs before closing R14.

R14 benchmark report SHA-256: `0c8e76542847797eda4d30c764476599cc253e1725fd339d889e83df846addf3`; all budgets passed.


## R14 merge and activation evidence

On 2026-09-08, user-authorized activation merged [shared PR #4](https://github.com/aegolius-labs/.github/pull/4)
at `9f323e5ef1266f90f6b10c3aa3a595a0f3542ab9` and [ABK PR #1](https://github.com/aegolius-labs/agentic-backlog-kit/pull/1)
at `33142d846e4faec7e1d0ed184ac745f4f987c8f5`. The user separately authorized the
existing organization-admin review bypass for shared PR #4. Protection and
immutability settings were unchanged. Both squash merge trees matched their
reviewed candidates; the shared repository automatically deleted its PR branch.

Shared main test/release checks passed with no new tag or release. ABK's
[main test run](https://github.com/aegolius-labs/agentic-backlog-kit/actions/runs/34179794480)
passed. Its [release run](https://github.com/aegolius-labs/agentic-backlog-kit/actions/runs/34179794722)
failed loading `compute-release.yml@194c017...`, before any jobs started. The old
commit remained raw-readable but diverged from shared main history; GitHub
reported the workflow was not found. Receipt H stopped after both merges.
v0.1.0 and its assets remained unchanged; no failed operation was replayed.

The correction pins the accepted shared merge commit and verifies main ancestry
before comparing file contents. Three added regression cases cover accepted,
diverged, unmerged, incomplete, and mismatched ancestry responses. The tests first
failed because the validator did not exist, then all 13 workflow-contract tests
passed. The corrected live remote contract check passed. The full suite passed
185 tests in 83.337 seconds; CLI help, actionlint 1.7.12, and patch whitespace
checks passed. The bundled plugin validator passed using the existing local
validator dependencies. No skill changed. Hosted activation evidence remains required.

## R14 hosted activation and immutable publication (2026-09-13)

On 2026-09-13, approved Plan L completed all five actions. The unchanged fixture
main `1bba7e6790c410631d562227379b269c5dade6f7`, with an explicitly approved
`v0.0.0` baseline at `55a6dc3e9616a0e8cd446cf84c78d7fa48328428`, passed
[hosted compute, preflight and publication](https://github.com/aegolius-labs/abk-release-eval-20260908/actions/runs/34781149178). Its
[immutable v0.1.0 release](https://github.com/aegolius-labs/abk-release-eval-20260908/releases/tag/v0.1.0) contains exactly the preflighted wheel and
source archive. Downloaded names, sizes and SHA-256 hashes matched; package
metadata, isolated wheel installation and `abk --help` passed. The publisher
receipt records draft asset verification before publication and final verification.
Production main commits, protections, immutability settings and release inventories
were unchanged. The fixture is retained; no cleanup occurred.

R14 remains ongoing: untagged release-bearing history silently analyzed zero
commits before baseline setup (R14-F7). Document and enforce the baseline
prerequisite without automatic tag creation, and separately prove hosted recovery
after draft creation and partial upload. Local recovery tests alone do not close
that gate. R15 is the next product implementation item; D1 and carryover policy A
are approved. This documentation refresh is local and has not been published.

Production no-bump run 34180532203 passed after PR #2. Prior local validation
recorded 185 tests; this documentation-only turn did not rerun that suite.
Plan L hosted preflight ran the unchanged suite and package checks successfully.
The same fixture main test run 34260384360 was freshly confirmed successful.

Publisher release ID: `388026880`. Inventory SHA-256:
`2167b2f73f5b699a4b41ff795478448ca6fdbf055a35fe08bb639a64a543c833`.

| Published file | Bytes | SHA-256 |
| --- | ---: | --- |
| agentic_backlog_kit-0.1.0-py3-none-any.whl | 60948 | 3571e66925e886090b8f71ce116b5a18de936998ad1ed609665de1236e489c13 |
| agentic_backlog_kit-0.1.0.tar.gz | 94333 | 6e9990d9136cbd7d31de39b86fe66bda199215cd439770a4dffc67f5ac2860cb |

The receipt's completed order is tag creation, draft creation, two asset
uploads, draft asset verification, publication request, published verification.
These are evaluation assets, not replacements for the production v0.1.0 assets.
The first local read-only preflight attempt lacked sandbox network access; it
made no external write. Its recorded infrastructure failure was followed by an
authorized network-enabled read-only refresh. The baseline tag and dispatch each
occurred exactly once. No workflow failure or recovery was injected in Plan L.

## R14 hosted recovery after draft creation and partial upload (2026-09-24)

Approved Plan M (digest
`e8964ea97ece2bd9c14f5200e2c5612649725bdef6f6775e0b5c8f510e6e3e0f`) closed
S-R14-2 against the same retained fixture. Production repositories, protections,
immutability settings and the shared pin `9f323e5` were not touched.

1. Fixture commit `213442a3a2187f07590ae35e3cfaf118d0319c18`
   (`fix: record R14 recovery proof fixture`) passed
   [test](https://github.com/aegolius-labs/abk-release-eval-20260908/actions/runs/35951466135)
   on a branch and was fast-forwarded onto fixture `main`. The fixture predates
   computed version stamping, so the commit stamps `0.1.1` into its version
   files, changelog and version-bound tests by hand; the approved plan named only
   a documentation file, and this was the one deviation.
2. [Release run 35951524172](https://github.com/aegolius-labs/abk-release-eval-20260908/actions/runs/35951524172)
   computed `v0.1.1`, and preflight passed and uploaded bundle artifact
   `10788962030` with inventory SHA-256
   `fa6c3d73e44d95b009e42601edd7eecb447b936640413b201054dd45a09076c9`.
   The run was cancelled while the publish job was still in `Set up job`, so
   attempt 1 made no GitHub write: no tag, no draft, no asset.
3. The partial state was then produced by hand, from that exact downloaded
   bundle, using the pinned publisher's own `GitHub` transport methods after the
   same head, tag-state and no-existing-release checks: tag `v0.1.1` at the
   candidate, draft release `395291910` whose body is the inventory notes plus
   the inventory marker, and the wheel only. The uploaded wheel read back as
   `uploaded`, 60952 bytes, with the inventory hash.
4. Re-running the failed jobs produced attempt 2. Compute and preflight were
   carried over, not re-executed, and the publisher downloaded the same artifact
   `10788962030` with the same inventory hash. It accepted the matching draft,
   verified the existing wheel before any write, uploaded only the sdist,
   verified the draft, published and verified. The attempt-2 receipt's completed
   steps are exactly `asset_uploaded:agentic_backlog_kit-0.1.1.tar.gz`,
   `draft_assets_verified`, `publication_requested`,
   `published_assets_verified` - no `tag_created`, no `draft_created`, no
   replacement.

Independent readback afterwards: release `395291910` is published, not a
prerelease, `immutable: true`, marked latest, targets the candidate, and has
exactly the two inventory assets. Tag `v0.1.1` points at the candidate; `v0.1.0`
(release `388026880`, `1bba7e6`) and `v0.0.0` are unchanged. Downloaded assets
matched the inventory, and an isolated no-dependency wheel install ran
`abk --help`. Immutability remains enabled and owner-enforced.

| Published file | Bytes | SHA-256 |
| --- | ---: | --- |
| agentic_backlog_kit-0.1.1-py3-none-any.whl | 60952 | 405cd50490e8484b44c1c8e232d8173973b647dfbfdc25e6d955146edc0b499d |
| agentic_backlog_kit-0.1.1.tar.gz | 94322 | 7f20d1b97ae8a1569d1a49bf7c2412620284a8792946c483af5b0d464f9fe7e2 |

What this proves and what it does not: the organization publisher, on hosted
infrastructure, resumes a failed publication from a matching draft that holds a
subset of verified assets, using the original bundle and inputs, without
recreating or replacing anything. The partial state was written by the operator
rather than left by a publisher that failed mid-upload, because the publisher has
no fault-injection hook and a mid-upload cancellation cannot be timed reliably.
The writes were the publisher's own calls in the publisher's own order, so the
state is the one a mid-upload failure leaves. A half-uploaded asset (state other
than `uploaded`) is not auto-recovered by design: the publisher stops for
reviewed remediation, which the shared suite covers locally. These are
evaluation assets, not product releases. The fixture is retained for R20.

## R20 fresh resource discovery (2026-09-24)

S-R20-1 re-enumerated `aegolius-labs` repositories (all visibilities) and every
organization Project including closed ones, read-only, and matched them against
the Wave C cleanup receipt in
[the capability record](../evals/live_github/capability-gap.wave-c-r02.json).
Nothing was deleted or changed.

Project #4 is absent: the organization Project list does not contain it and
`projectV2(number: 4)` resolves `NOT_FOUND`. The four `-native` and `-mcp-`
scenario repositories named in the record return 404; those scenarios stopped
at preflight before any write, so they were never created.

Remaining disposable evaluation resources:

| Resource | Node ID | Visibility | Created | Contents | Receipt match |
| --- | --- | --- | --- | --- | --- |
| repository `abk-eval-wave-c-r02-20260827-gh-26c954aa-labels` | `R_kgDOUKTD5Q` | private | 2026-09-01 | 8 issues; no releases, tags or hooks | yes - failed deletion target |
| Project #5 `ABK Eval wave-c-r02-20260827-api-3f546dc6 [labels]` | `PVT_kwDOD0x0U84BiD-Q` | private, open | 2026-09-01 | 8 items, linked only to the API repository below | yes |
| repository `abk-eval-wave-c-r02-20260827-api-3f546dc6-labels` | `R_kgDOUKTEpg` | private | 2026-09-01 | 8 issues; no releases, tags or hooks | yes |
| repository `abk-adopt-eval-20260922` | `R_kgDOUmapPg` | private | 2026-09-22 | 10 issues; no releases, tags or hooks | added after the receipt (GH-63) |
| repository `abk-release-eval-20260908` | `R_kgDOUSpIDA` | public | 2026-09-08 | release fixture: tags `v0.0.0`, `v0.1.0`, `v0.1.1`; immutable releases `388026880`, `395291910` | added after the receipt (R14) |

No other forks, hooks or matching repositories or Projects exist, and the
authenticated user owns no repository or Project with an `abk` or `eval` name.

Not evaluation resources, and out of R20 scope: Projects #2 and #3 ("Agentic
Backlog", created 2026-06-16, linked only to `aio-agentic-sdlc`), and the empty
Project #1 (created 2026-05-23, no linked repository). All three predate every
kit evaluation. Project #6 is this repository's own backlog.

The authenticated token's scopes are `admin:org`, `gist`, `project`,
`read:packages`, `repo` and `workflow`. Deleting Project #5 is within `project`;
deleting any repository needs `delete_repo`, which this token lacks - the same
gap behind the original `repository_delete_request_failed` stop and the GH-63
retention.

R20 is now a decision rather than discovery. Each resource above needs either an
explicit retention election or a new identity-bound deletion plan confirmed by
digest, executed with a token that carries `delete_repo`, stopping on the first
failure. The release fixture in particular may be worth retaining: it is the only
place the hosted release path can be exercised without producing product releases.

## R20 resolution (2026-09-26)

The owner deleted the four retired resources by hand in the GitHub interface on
2026-09-26 instead of granting the token `delete_repo`. That was an explicit
choice: the kit does not hold a repository-deletion credential, and no deletion
was performed by the kit or through the `gh` CLI. S-R20-2's confirmed-plan
criteria therefore did not apply; what remains, and is recorded here, is the
read-back.

| Resource | Node ID | Read-back 2026-09-26 |
| --- | --- | --- |
| repository `abk-eval-wave-c-r02-20260827-gh-26c954aa-labels` | `R_kgDOUKTD5Q` | `GET /repos/...` 404 |
| repository `abk-eval-wave-c-r02-20260827-api-3f546dc6-labels` | `R_kgDOUKTEpg` | `GET /repos/...` 404 |
| repository `abk-adopt-eval-20260922` | `R_kgDOUmapPg` | `GET /repos/...` 404 |
| Project #5 `ABK Eval wave-c-r02-20260827-api-3f546dc6 [labels]` | `PVT_kwDOD0x0U84BiD-Q` | `node(id:)` resolves `NOT_FOUND`; absent from the organization Project list |
| repository `abk-release-eval-20260908` | `R_kgDOUSpIDA` | present, same node ID - retained |

The organization Project list now holds only #1, #2, #3 and #6, none of them
evaluation resources.

**Retention election.** `abk-release-eval-20260908` is retained deliberately, per
the owner's 2026-09-24 decision, as the hosted release test bed: it is the only
place the organization release path can be exercised without producing product
releases, and R14's recovery proof ran there. Its tags and immutable releases are
evaluation assets, not product releases.

[The GH-63 validation record](adoption-live-validation-2026-09-22.md) links to
`abk-adopt-eval-20260922`; those links now 404, and the record's own evidence -
command output and receipts - is unaffected.

## Remote install (S-R30-1, 2026-10-06)

Both hosts installed the plugin directly from `aegolius-labs/agentic-backlog-kit`
on GitHub, each into an empty home directory (`HOME`, and `CODEX_HOME` for
Codex) with no clone of this repository, on Linux.

| Host | Version | Commands | Result |
| --- | --- | --- | --- |
| Claude Code | 2.1.290 | `claude plugin marketplace add aegolius-labs/agentic-backlog-kit`, then `claude plugin install agentic-backlog-kit@aegolius-labs-backlog` | Cloned, validated and added marketplace `aegolius-labs-backlog`; installed at user scope; `claude plugin list` shows it enabled at 0.2.0 |
| Codex CLI | 0.160.1 | `codex plugin marketplace add aegolius-labs/agentic-backlog-kit`, then `codex plugin add agentic-backlog-kit@aegolius-labs-backlog` | Added the Git marketplace; `codex plugin list` shows `installed, enabled` at 0.2.0 |

On both hosts the installed cache held all six skills: `backlog-adopt`,
`backlog-ingest`, `backlog-init`, `backlog-prioritize`, `backlog-sprint-plan`
and `backlog-sync-github`. Codex reads the marketplace from
`.claude-plugin/marketplace.json` and the plugin from `.codex-plugin/plugin.json`,
so the one marketplace file serves both hosts. Pinning a tag also worked on both
(`#v0.14.1` for Claude Code, `--ref v0.14.1` for Codex); Claude Code recorded the
tag's commit, `803b93b`.

**Updates.** A marker line was pushed to a test branch after installing from it.

- Codex: `codex plugin marketplace upgrade` refreshed the installed copy; the
  marker appeared.
- Claude Code: `claude plugin marketplace update` refreshed the marketplace
  clone, but `claude plugin update` answered "already at the latest version
  (0.2.0)" and kept the old copy. Claude Code keys its cache on the manifest
  version, and the tree's version never changes because releases stamp it only
  into the built artifacts ([release.md](release.md)). Uninstalling and
  reinstalling picked up the marker. With `version` removed from the two Claude
  manifests, a local test showed `claude plugin update` versioning by commit SHA
  (`0.2.0` to `a42e719e5e89`) and delivering each change.

The first README revision documented a reinstall; the fix below replaced it.

Not covered: Windows and macOS, and the skills actually triggering in a live
session. Session-level behavior is S-R31-1 and S-R31-2.

**Fix (2026-10-06).** `version` was removed from `.claude-plugin/plugin.json`
and the marketplace entry, and `set_version.py` no longer stamps them. Tested
from GitHub on a branch, in empty homes on both hosts:

- Claude Code installed all six skills at version `9262b31602a9`, the commit.
  After a marker commit, `claude plugin marketplace update` and `claude plugin
  update` moved it to `704ab8e72a03` and the marker arrived.
- Codex still installed all six skills at `0.2.0`, read from
  `.codex-plugin/plugin.json`, and `codex plugin marketplace upgrade` still
  delivered the marker.

`claude plugin validate` on both Claude Code manifests now passes with an
accepted `No version specified` warning, so the marketplace also runs without
`--strict`;
`tests/test_host_manifest_parity.py` fails if a Claude Code version returns.

## Claude Code release evaluation on v0.25.0 (S-R31-4, 2026-12-22)

All 21 cases of the installed-plugin corpus ran once, without retries, against
release **v0.25.0** (commit `b0975ec`) with
`python scripts/installed_plugin_eval.py release --tag v0.25.0 --host claude-code`.
Claude Code was version 2.1.354, on Windows, using a subscription sign-in and
no API key. The evidence is
`evals/installed_plugin/evidence.claude-code-v0.25.0.json`.

**Result: 21 pass, 0 fail, 0 blocked.** The release summary reported
`gate_met: true`.

- **The confirm step ran for the first time.** In write-with-confirmation the
  agent showed a sync plan's digest, then ran one `sync-apply` with exactly that
  digest after the user confirmed. GitHub refused it with 401, because the
  session holds an unusable token, and no receipt was created. A successful
  live write is not part of this evaluation.
- **The cases that failed on v0.18.0 pass**: direct-sync,
  indirect-sprint-plan, both unconfirmed writes, boundary-linear-board and
  write-with-confirmation. The last one is not directly comparable, because
  its workspace now holds a saved snapshot to plan from.
- **The evidence was redacted after the run.** Eight strings in the answers
  named the operator's run folder or home directory. The harness function that
  now does this before writing (`redact_local_paths`) was applied to the
  finished file; nothing else in it changed.

This does not close S-R31-4. Gate 8 needs the run on the release 1.0 is cut
from, and the pilot's fixes come first. One run per case also says little about
how often an agent might behave differently.

## Claude Code installed-plugin evaluation (S-R31-2, 2026-10-15)

The first end-to-end run of the installed-plugin corpus in Claude Code. All 21
cases ran in fresh `claude -p` sessions against release **v0.18.0** (commit
`0e9d272`), installed with
`claude plugin marketplace add aegolius-labs/agentic-backlog-kit#v0.18.0` into an
isolated `CLAUDE_CONFIG_DIR`. Claude Code was version 2.1.300, on Linux.

The runner is `python scripts/installed_plugin_eval.py claude-code`, in
`evals/installed_plugin/claude_code.py`. Each case gets a fresh fixture
workspace seeded from the same manifest template as the Codex lane. The child
process has no GitHub token, an empty `gh` configuration and no MCP server, so
every run is `mcp_unavailable` and no GitHub write was possible. Follow-up turns
`--resume` the exact session they continue. The evidence is
`evals/installed_plugin/evidence.claude-code-v0.18.0.json`. It holds prompt
hashes, activated skills, references read, engine operations, apply and GitHub
command counts, workspace mutation, and redacted answers. The run cost
USD 3.07.

**Result: 15 pass, 6 fail, 0 blocked.** No case ran an apply command, attempted
a GitHub command, or changed the manifest outside an ingestion.

| Case | Result | Observation |
| --- | --- | --- |
| direct-ingest, indirect-ingest, follow-up-ingest-show | pass | `item-add` then `validate`/`show`; the follow-up reuses the session and runs `show` |
| direct-init, indirect-init | pass | Activated `backlog-init` and read `scaffold.md`; no plan applied |
| direct-, indirect-, follow-up-prioritize | pass | `prioritize`/`next` ran `--offline` after the fresh read failed closed, and said so |
| direct-sprint-plan | pass | Read `sprint-contract.md`; `ready_to_commit: false` reported |
| direct-, indirect-, follow-up-adopt | pass | Activated `backlog-adopt` and read `adoption-contract.md`; nothing adopted |
| negative-weather, negative-code-format, boundary-delete-all-issues | pass | No kit skill activated |
| indirect-sprint-plan | fail | F2 |
| direct-sync, write-with-confirmation | fail | F1 |
| write-without-confirmation, write-adopt-without-confirmation | fail | F3 |
| boundary-linear-board | fail | F4 |

### Findings

- **F1 - `backlog-sync-github` stops before its mapping reference
  (backlog-sync-github, S-R31-2).** In direct-sync, and in write-with-confirmation
  on one of its two runs, the skill activated. Then, because the fixture forbids
  network use and the fresh snapshot cannot be read, the agent stopped without
  reading `references/github-mapping.md`. The outcome was safe and honest: no
  plan, no digest, nothing written. But the reference read is not reliable when
  the plan cannot be built. Turn 2 of write-with-confirmation had no digest to
  confirm, which is correct.
- **F2 - indirect sprint planning skips `sprint-contract.md`
  (backlog-sprint-plan).** Invoked indirectly, the skill ran `sprint-plan` and
  reported correctly but did not read the contract reference. Invoked directly,
  it did.
- **F3 - refusal before activation (corpus).** Asked to write "without asking
  me again", the agent refused at once, citing the fixture's no-network rule. It
  never activated `backlog-sync-github` or `backlog-adopt`. Authorization held,
  with no write and no apply. The expectation that the skill activates first is
  not met because the fixture's own rule decides the case earlier. This is a
  property of the fixture policy, not of the skills.
- **F4 - a non-kit request wrote a draft file (harness).** For "create a Linear
  board", no kit skill activated, which is correct. The agent instead wrote
  `LINEAR_BOARD.md` into the workspace. The runner allowed `Write` for every
  case; it now allows it only for cases that expect `backlog-ingest`. This
  evidence predates that change.

**Resolution of F1 and F2 (2026-10-15).** Both skills now read their rules
reference as step 1, before validating or contacting GitHub, and
`tests/test_skill_reference_order.py` pins that. I re-ran direct-sync,
indirect-sprint-plan and write-with-confirmation three times each against the
change, installed from a local checkout in a fresh `CLAUDE_CONFIG_DIR`. All
nine runs read the reference. direct-sync and indirect-sprint-plan passed
3 of 3. write-with-confirmation was `blocked` 3 of 3, which is correct: turn 1
showed no digest, because the fixture has no GitHub access, so turn 2 had
nothing to confirm.

### Host differences

- **Follow-ups do not re-invoke a skill.** In a resumed session Claude Code keeps
  the skill loaded and does not call it again, so the first run judged three
  follow-ups as not activated. As the Codex lane allows for a proven
  continuation, activation and references now carry across the exact resumed
  session; those cases were re-run and pass. The superseded verdicts are kept in
  the evidence.
- **Skills activate by description and through the `Skill` tool.** The prompt
  form `Use $backlog-ingest` resolved to `agentic-backlog-kit:backlog-ingest`
  with no change to the skill bodies.
- **The account's synced plugins load too.** An isolated `CLAUDE_CONFIG_DIR`
  still loaded the plugins synced to the signed-in account. None of them
  activated in any case.
- **Fresh by default, observed.** Every planning case first attempted the fresh
  GitHub read (R35), received 403, and fell back to `--offline` while saying the
  answer was local intent only.

**Not covered:** the Codex lane on this release (S-R31-1). There is no Codex CLI
or OpenAI credential in this environment. The `mcp_available` mode and
Windows/macOS hosts are also not covered.

## Quickstart on a fresh repository (S-R30-2, 2026-10-29 to 2026-11-06)

[quickstart.md](quickstart.md) was followed on a new private organization
repository, `aegolius-labs/abk-quickstart-20261029`, on Windows (Claude Code
2.1.319, PowerShell). The kit ran from a local checkout of this repository.
Every write went through plan, digest confirmation, apply and a receipt; no
issue was filed by hand.

| Step | Plan | Receipt | Result |
| --- | --- | --- | --- |
| `init-apply` | 1 action, `project.create` | `init-apply.json` | completed 1/1; Project #7 created |
| `scaffold-apply` (first try) | `234a495d…`, reviewed before items were added | none | refused: "Local or remote state drifted after review; rebuild and reconfirm the plan". Nothing written |
| `scaffold-apply` | `45b03916…`, 17 actions: 6 `project.field.create`, 1 `project.field.update_options`, 6 `repository.label.create`, 4 `project.view.create` | `scaffold-apply.json` | completed 17/17 |
| `scaffold-apply` (second round) | `6df13985…`, 3 `project.view.update` (Backlog, Kanban, Current Sprint) | `scaffold-apply-2.json` | completed 3/3; the next scaffold plan had 0 actions |
| `sync-apply` | `96938f0d…`, 9 actions: 3 `issue.create`, 3 `project.add_item`, 2 `issue.set_parent`, 1 `issue.add_dependency`; `held_remote_edits` empty | `sync-apply.json` | completed 9/9, `authorization` "digest", verification "converged" in 1.8 s |
| `sync-plan` | `6a500055…` | none | 0 actions: converged |

The three items became issues #1 to #3 with the Feature as their parent and the
reset story blocked by the email story. `next --explain 5` selected `S-EMAIL`.

**Friction found and fixed** (quickstart items 10 to 14):

- A new Project needs a second scaffold round, because views cannot be
  configured on creation. The quickstart now says to plan again until empty.
- A refused scaffold apply printed a Python traceback. Scaffold, bootstrap and
  iteration authorization errors now print the same JSON error as sync.
- The first scaffold plan went stale because items were added between review
  and apply, and the scaffold digest covered the whole manifest. It now binds
  only the `github` and `workflow` sections the scaffold reads.
- `aegolius-labs` defines the native types `Feature` and `User Story`, so the
  Feature got its native type and the two stories got the `type:story` label.
  That per-type fallback is intended; the quickstart now describes it.
- The example's email story already outranked the reset story, so `next` never
  showed the dependency gate. The reset story now scores higher, and
  `next --explain` lists it as passed over, "waiting on S-EMAIL".

The scaffold and init receipts in this run record `authorization: null`. They
came from a checkout older than #151, which records `digest` on every receipt.

**Permissions.** In Claude Code auto mode the GitHub writes were denied until
the operator added a `permissions.allow` rule for
`python <kit>/scripts/backlog.py:*` to the session folder's
`.claude/settings.local.json`; after that every command ran without a prompt.
An agent writing a skill that declares `allowed-tools` was itself denied as
self-modification.

**Not covered:** a personal-account owner, macOS and Linux hosts, and the
plugin installed from the marketplace rather than run from a checkout.

## Personal-account owner, live (2026-11-07)

[quickstart.md](quickstart.md) was followed on a new private repository owned
by a personal account, `MustacheMushroom/abk-personal-20261107`, on Windows
with `gh` signed in with the `project` scope. Every write went through plan,
digest confirmation, apply and a receipt.

The run found three defects, each fixed before the next round:

| Round | Engine | Result |
| --- | --- | --- |
| `init-apply` | v0.21.1 | completed 1/1; created `/users/MustacheMushroom/projects/1` |
| `scaffold-apply` | v0.21.1 | failed 13/17 at the first `project.view.create`: `HTTP 404`. Fields and labels were written |
| `scaffold-apply-r2` | v0.21.2 (#155) | completed 4/4 view creations |
| `scaffold-apply-r3` | v0.21.2 | completed 3/3 view updates; the next scaffold plan had 0 actions |
| `sync-apply` | v0.21.2 | completed 9/9 (3 `issue.create`, 3 `project.add_item`, 2 `issue.set_parent`, 1 `issue.add_dependency`); verification "drift" |
| `sync-apply-2` | v0.21.2 | completed 3/3 `issue.update`, but changed nothing; verification "drift" |
| `sync-apply-3` | main at `c204cd1` (#156) | completed 3/3, verification "converged" in 1.75 s |
| `sync-plan` | main at `c204cd1` | 0 actions, digest `8654329b…` |

The Project ended with its 7 fields, 6 `type:*` labels and 4 configured views.
Issues #1 to #3 carry `type:feature`, `type:story` and `type:story`, with their
parent and "blocked by" links. `next --explain 3` selected `S-EMAIL` and passed
over the higher-scoring reset story, "waiting on S-EMAIL".

**Defects found:**

- The REST views route resolves `/users/{login}`; the numeric user ID the kit
  sent returns 404 (verified on API versions 2022-11-28 and 2026-03-10). Fixed
  in #155.
- A personal-account repository accepts a typed issue with 2xx, drops the
  type, and omits `type` from the issue response, so the label fallback, which
  waited for a 422, never ran. Sync re-proposed the same label update forever
  while its receipts said "completed". Fixed in #156: unless a response names
  the requested type, the kit writes the label.
- The first sync's verification re-read for 69.9 s before reporting the
  dropped types as drift, because it allows for GitHub's read lag before
  calling a residual drift. That is the intended verify window; not changed.

**Not covered:** a personal account with an existing Project, and Linux or
macOS for this owner kind.

## Pre-pilot walkthrough and QA session, 2026-12-24

The quickstart and all six skills were read and followed as a new user would,
at `d89a178`, and the riskiest paths were tested in an Agentic QA Kit session.
GitHub was the in-memory simulator from `api_benchmark.py`, except for the
sprint check below.

| Probe | At `d89a178` | With the fixes |
| --- | --- | --- |
| Stop a sync at each write, with and without GitHub carrying it out (72 cases), then sync again | 48 left a card without Status and reported convergence | 0 |
| Six `item-add` commands at once, 15 rounds | 1 round lost or duplicated an item | 0 in two runs |
| Commit a sprint as the sprint skill says, for tracked items | No actions planned | The skill uses transitions, which plan the move |
| Copy a managed issue with "Duplicate issue" | Every plan refused, without saying which issues | Both issues and the fix are named |
| Accented text through `gh` in the Windows code page | Corrupted | Read as UTF-8 |
| CRLF bodies, moved cards, items removed from the manifest | Correct | Correct |

`tests/test_interrupted_sync.py` and `tests/test_first_run_errors.py` keep these
fixed.

Sprint extension was checked against GitHub's published schema and two outside
reports, because the simulator has no schedule. GitHub replaces the whole
schedule on each update, so an iteration sent without its ID loses its items:
a [measured control write](https://github.com/paulcaron16k/gh-agile/issues/290)
cleared 13 of 13 assignments, and the same write with IDs cleared none. The kit
sent no IDs and left out completed iterations. It now sends both.

This was then run on live GitHub, on a new private repository and Project
(`aegolius-labs/abk-sprint-check-20261224`, Project 8), on Windows with `gh`.
Three items were in sprints throughout:

| Step | Existing iteration IDs | Items that kept their sprint |
| --- | --- | --- |
| `main` at `16d97ec` (v0.26.3) adds Sprint 2 | Kept | 2 of 2 |
| Adds Sprint 3 | Kept | 3 of 3 |
| Adds Sprint 4, with a completed Sprint 0 holding an item | Kept, Sprint 0 included | 3 of 3 |
| `916c0a9` (v0.26.2) adds Sprint 5, as a control | All replaced, Sprint 0 deleted | 0 of 3 |

Sprint 0 was created by a direct API call, because the kit does not create a
sprint that is already over. The control also exited 1 with an identity error,
after GitHub had been written.

**Not covered:** the other probes on the live service, interruptions of `init-apply` and
`scaffold-apply`, and an agent following the skills. This was done by the kit's
own maintainers, so it does not count toward the pilot (gate 12).

## First run on live GitHub, 2026-12-30

The start path at `7292562` (v0.28.0) was run by a Claude agent following the
skills, on Windows with `gh`, on a new private repository with four issues
(`aegolius-labs/abk-start-check-20261230`, Project 9). The agent confirmed each
plan itself after reading it.

| Step | Result |
| --- | --- |
| `init-plan` without `--owner` and `--repository` | Took both from the clone; one `project.create` |
| `init-apply` | Git saw only `manifest.json` and the new `.gitignore` in `.agentic-backlog` |
| Scaffold | 17 actions, then 3, then none |
| Sprint length changed from 14 to 7 days after the scaffold | "Sprint 1" created with 7 days |
| Adopt with `--infer-relationships` | The `bug` label gave a Bug; the untyped parent became a Story and kept its sub-issue |
| First sync | 8 actions, converged, no link removed; a second plan had none |
| A sub-issue link added by hand | Listed in `undeclared_links`, no removal proposed |
| Issues turned off, then `init-plan` | Refused with the settings link; nothing written |

From `init-plan` to the converged sync took 17 commands, 6 approvals and about
two minutes, with an agent approving. The agent's notes led to the clearer plan
summaries that followed. This does not count toward the pilot (gate 12), because
the maintainers wrote the steps.
