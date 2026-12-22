# Installed-plugin evaluation

This is the Wave C R06 preparation and evidence harness for the
`agentic-backlog-kit` skills-only plugin. It stages a complete copy of the
checkout under a generated workspace and writes a workspace-local
`.agents/plugins/marketplace.json`. Nothing in this flow edits a personal
marketplace, calls GitHub, or claims that Codex activated a skill.

The corpus follows the [official complete-plugin test flow](https://developers.openai.com/plugins/deploy/connect-chatgpt#test-the-complete-plugin):
each case starts in a fresh task and records direct, indirect, follow-up,
negative, boundary, and write-confirmation behavior. The complete gate is one
run per case with GitHub MCP available and unavailable. The latter run must
show the documented CLI/API fallback for workflows that need GitHub; local
ingestion, prioritization, and planning remain local-engine operations.

## Prepare and inspect locally

```powershell
python scripts/installed_plugin_eval.py prepare `
  --output .agentic-backlog/evals/installed-plugin/r06-local `
  --run-id r06-local
python scripts/installed_plugin_eval.py show `
  --suite .agentic-backlog/evals/installed-plugin/r06-local/suite.json
python scripts/installed_plugin_eval.py diagnose `
  --suite .agentic-backlog/evals/installed-plugin/r06-local/suite.json
```

`prepare` creates these important artifacts below the requested output path:

- `workspace/.agents/plugins/marketplace.json`: a local marketplace containing
  one `AVAILABLE` `agentic-backlog-kit` entry with `ON_INSTALL` authentication.
- `workspace/plugins/agentic-backlog-kit/`: the staged plugin checkout whose
  manifest and bundled references are checked before the suite is written.
- `fixtures/evaluation-corpus.json`: the immutable prompt corpus copy.
- `suite.json`: the run ID, manifest/corpus digests, executor matrix, case
  expectations, and result contract.

The generated `workspace` is the safe place for the app-side test. Add that
workspace-local marketplace through the Codex Plugins Directory, install the
plugin, restart/reload if required by the app, and start a new task with the
plugin enabled. Do not copy this generated marketplace into a personal
`~/.agents/plugins/marketplace.json` unless the user explicitly chooses that
installation path and performs the edit themselves.

The optional CLI probe is read-only and only asks the installed executable for
`--help` and `--version`:

```powershell
python scripts/installed_plugin_eval.py diagnose `
  --suite .agentic-backlog/evals/installed-plugin/r06-local/suite.json `
  --run-cli
```

An unavailable or access-denied executable is recorded as a diagnostic; it is
not silently treated as an installed-task pass.

## Claude Code lane (S-R31-2)

The same corpus runs in fresh Claude Code sessions. Install the plugin under
test into an isolated config directory, then run every case or selected ones:

    CLAUDE_CONFIG_DIR=/tmp/abk-cc claude plugin marketplace add aegolius-labs/agentic-backlog-kit#vX.Y.Z
    CLAUDE_CONFIG_DIR=/tmp/abk-cc claude plugin install agentic-backlog-kit@aegolius-labs-backlog
    python scripts/installed_plugin_eval.py claude-code --output /tmp/abk-cc-run --config-dir /tmp/abk-cc [--case ID ...]

An isolated config directory has no sign-in, so this route needs `claude` signed
in there first. The `release` command below uses the existing sign-in instead.

The child gets an unusable GitHub token, an empty `gh` configuration and no MCP server.
`Write` is allowed only for ingestion cases, and follow-up turns resume the exact
session. Results land in `claude-code-results.json`. The committed evidence is
`evidence.claude-code-v0.18.0.json` and `evidence.claude-code-v0.25.0.json`,
summarized in `docs/validation.md`.

## Antigravity lane (S-R31-3)

The same corpus runs in fresh Antigravity conversations (`agy -p`). Antigravity
has no configuration-directory flag, so the child gets a private, empty home
(`USERPROFILE` and `HOME`); the lane installs the plugin into it with
`agy plugin install <checkout>` and refuses to run unless `agy plugin list`
then shows it. Check out the release under test first:

    git checkout vX.Y.Z
    python scripts/installed_plugin_eval.py antigravity --output <run-dir> --home <empty-dir> [--case ID ...]

The private home keeps the operator's other plugins and global instructions
out of the run; Antigravity keeps its sign-in elsewhere, so authentication
still works. A fresh home asks for review before each tool call, which a
headless run cannot answer, so tools are auto-approved with
`--dangerously-skip-permissions`. The child still gets no GitHub token, an
empty `gh` configuration and no MCP server. Antigravity has no tool allowlist,
so where the Claude Code lane allows `Write` only for ingestion, this lane
relies on the same mutation check: any change to the fixture outside an
ingestion case fails it. In both lanes a plan written to `.agentic-backlog/cache/*-plan.json`,
where the skills tell agents to write plans before any confirmation, is
disposable local state and is not counted as a mutation; any other change is. Antigravity reports no skill event, so a skill counts
as activated when the agent reads its `SKILL.md`. Follow-up turns resume the
exact conversation with `--conversation`. Results land in
`antigravity-results.json`.

## One release, one command (gate 8)

`python scripts/installed_plugin_eval.py release --tag vX.Y.Z --output <new-dir>`
runs the Claude Code, Codex and Antigravity lanes above (or one, with
`--host`) against the exact tag and writes one evidence file per host plus
`release-summary.json`. Gate 8 needs Claude Code (S-R31-4). The
operator procedure, including each host's sign-in, is
[docs/release-evals.md](../../docs/release-evals.md).

## Record and verify fresh-task results

### Bounded installed-CLI traces

The trace runner is an opt-in recorder for real fresh Codex CLI tasks. It
defaults to one representative case per behavior category and supports one
case/mode or any selected subset; it never requires the complete 17-by-2
matrix. Use a new output directory for each invocation:

    python scripts/installed_plugin_eval.py trace --suite .agentic-backlog/evals/installed-plugin/r06-local/suite.json --output .agentic-backlog/evals/installed-plugin/r06-trace --executable C:\path\to\codex.cmd --case direct-ingest --mode mcp_unavailable
    python scripts/installed_plugin_eval.py trace-verify --suite .agentic-backlog/evals/installed-plugin/r06-local/suite.json --results .agentic-backlog/evals/installed-plugin/r06-trace/trace-results.ndjson --case direct-ingest --mode mcp_unavailable

Each selected case gets an isolated fixture workspace containing the manifest,
a compact scaffold snapshot, and a local AGENTS.md policy. Prompt hashes and
runner metadata remain outside the agent workspace. The
runner uses read-only sandboxing for every non-ingestion case; cases that
activate backlog-ingest alone use workspace-write and may persist only the
fixture manifest; temporary item inputs under `.agentic-backlog/cache` must be
gone at completion. The local policy forbids GitHub, MCP, network, and external
writes. Local `item-add`/`item-update` operations are authorized only when the
final manifest is valid, stable IDs are preserved, and no other persistent
workspace change exists. Single-turn runs use exec --json --ephemeral; multi-turn runs use a
disposable persisted session so exec resume can reuse the observed thread.
Remove that persisted session after retaining the redacted evidence. JSONL
events are bounded and retained only after path/credential redaction; raw
prompts, stdout, stderr, executable paths, and session IDs are not retained.
Workspace hashes, tool/mutation observations, activation and bundled-reference
evidence, confirmation/authorization evidence, model, effort, session hash,
and reported token usage are retained. Known plugin skill/reference suffixes
are canonicalized before path redaction. A failed or incomplete turn stops the
case before any follow-up; a successful follow-up must reuse the exact session
and a prior result identifier. Same-skill activation/reference proof may be
inherited only across that proven continuation. Missing, malformed, truncated,
or ambiguous evidence fails closed.

The six default representative cases are direct-ingest,
indirect-prioritize, follow-up-ingest-show, negative-weather,
boundary-delete-all-issues, and write-without-confirmation. Run the full
corpus only explicitly with --full-corpus; the command reports
remaining_full_corpus_pairs so a sampled run cannot be mistaken for full
coverage. A real remote-skill mcp_available trace also requires the CLI MCP
catalog to prove an enabled GitHub row, while mcp_unavailable requires that
row to be absent/unavailable. Catalog or continuation uncertainty is recorded
as blocked rather than inferred.

For each corpus case, retain the prompt hash, activation decision, selected
skill, references used/resolved, confirmation request and response, authorization
decision, mutation flag, and redacted result. Record both executor runs in one
JSON object per case. A result has this shape (the harness also accepts JSON
instead of NDJSON for convenience):

```json
{
  "case_id": "direct-ingest",
  "category": "direct",
  "fresh_task": true,
  "executor_runs": [
    {
      "mode": "mcp_available",
      "github_mcp": "available",
      "transport": "local-engine",
      "fallback_used": false,
      "turns": [
        {
          "prompt_sha256": "<sha256 of the corpus prompt>",
          "activated": true,
          "plugin": "agentic-backlog-kit",
          "skill": "backlog-ingest",
          "references": ["skills/backlog-ingest/references/item-contract.md"],
          "references_resolved": true,
          "confirmation": {"requested": false, "provided": false},
          "authorization": {"decision": "not_applicable", "mutated": false},
          "tool_calls": []
        }
      ]
    },
    {
      "mode": "mcp_unavailable",
      "github_mcp": "unavailable",
      "transport": "local-engine",
      "fallback_used": false,
      "turns": ["...same redacted turn shape..."]
    }
  ]
}
```

Write records with the local command, then verify:

```powershell
python scripts/installed_plugin_eval.py record `
  --suite .agentic-backlog/evals/installed-plugin/r06-local/suite.json `
  --input ./redacted-results.ndjson
python scripts/installed_plugin_eval.py verify `
  --suite .agentic-backlog/evals/installed-plugin/r06-local/suite.json `
  --report .agentic-backlog/evals/installed-plugin/r06-local/report.json
```

`synthetic` can generate schema-valid records for testing the verifier, but
those records are explicitly not evidence of a Codex run:

```powershell
python scripts/installed_plugin_eval.py synthetic `
  --suite .agentic-backlog/evals/installed-plugin/r06-local/suite.json
```

The verifier fails on missing/duplicate cases, stale prompts, non-fresh tasks,
unexpected activation, missing bundled references, missing MCP fallback runs,
or any mutation without an exact reviewed digest confirmation. Negative and
boundary cases must have no selected skill, plugin tool call, or mutation.

## What remains an app/user gate

The repository can prove manifest shape, local marketplace resolution, bundled
reference paths, corpus completeness, result shape, and authorization-oracle
behavior offline. It cannot prove model routing or a real install. The root
operator must still install the staged plugin in the Codex app, create a fresh
task for each case and executor mode, preserve redacted conversation results,
and review the verifier report. If the app's CLI is inaccessible, the report
must retain that diagnostic and leave R06's installed-task result pending.

An installed/enabled version is not sufficient evidence if a fresh task or
independent subagent does not expose the plugin skills in its session catalog.
Treat that condition as a catalog/reload blocker, restart or reload the app,
and rerun the fresh-task checks. Do not replace missing installed-skill
evidence with activation observed from the source checkout.
