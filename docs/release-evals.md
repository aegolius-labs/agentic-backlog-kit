# Running the release evaluation

Production readiness gate 8 ([1.0 criteria](compatibility.md#10-criteria))
needs the installed-plugin corpus to pass in Claude Code against the release
1.0 is cut from (S-R31-4). Codex and Antigravity runs (S-R31-1, S-R31-3) are
deferred past 1.0 and use the same command. Each host needs its own sign-in,
so the run happens on the owner's machine. This page is the whole procedure.

For 1.0, only the Claude Code row below is needed:

```bash
git fetch --tags
python scripts/installed_plugin_eval.py release --tag vX.Y.Z --output ../abk-release-vX.Y.Z --host claude-code
```

## One-time setup (about 15 minutes)

You need each host's CLI on PATH and signed in. No key or password is ever
written into this repository, an environment file or a chat: each host keeps
its own sign-in in its own store.

| Host | Install | Sign in | Check |
| --- | --- | --- | --- |
| Claude Code | already installed | already signed in | `claude --version` |
| Codex | `npm install -g @openai/codex` | `codex login` (ChatGPT account), or `codex login --with-api-key` and paste an OpenAI key into Codex's own prompt | `codex --version` |
| Antigravity | install Antigravity so that `agy` is on PATH | sign in with your Google account in Antigravity | `agy --version` |

A Codex sign-in needs either a ChatGPT plan that includes Codex or an OpenAI
API account with credit. The earlier Codex run stopped on credit, not on the
plugin; the lane reports a provider refusal as `blocked`, never as a plugin
failure.

## Every host (after 1.0)

From an up-to-date checkout of this repository, with no `--host`:

```bash
git fetch --tags
python scripts/installed_plugin_eval.py release --tag vX.Y.Z --output ../abk-release-vX.Y.Z
```

It does, in order:

1. Extracts the exact tag with `git archive`, so local edits never leak into
   the run.
2. Checks that `claude`, `codex` and `agy` are on PATH and records their
   versions. A missing host is skipped with an install hint; the others run.
3. Runs every corpus case in a fresh session per host. The children get no
   usable GitHub token, an empty `gh` configuration and no MCP server, so
   nothing can write to GitHub. The confirmed-write case plans from a saved
   snapshot, shows the digest, and runs the apply once confirmed; it then stops
   at GitHub's refusal. Claude Code uses your existing sign-in and subscription, and
   an API key in the environment is ignored. Your own settings, plugins and MCP
   servers are kept out, and a session that still loads one fails its case.
4. Writes `evidence.<host>-vX.Y.Z.json` for each host, with your run folder and
   home directory replaced by `<run>` and `<home>`, and
   `release-summary.json`, whose `gate_met` is `true` when Claude Code passed
   every case. A session Claude Code refused to run, for example at a usage
   limit, is `blocked`, not `fail`: run the command again later. Other hosts are
   reported but do not decide the gate.

`--host codex` (repeatable) runs one host only, for a retry.

**Codex only, first time.** Codex lists a plugin only under the marketplace it
was installed from. If the summary's `codex` entry carries a `next_step`, run
the two commands it names (they add the prepared, workspace-local
marketplace to Codex and install the plugin from it), then rerun with
`--host codex`.

## Afterwards

Send back the output folder's `release-summary.json` and the
`evidence.*.json` files. They hold prompt hashes, the skills used, the
engine commands run and a short redacted copy of each answer; they hold no
credential and no local path. Results are committed next to
`evidence.claude-code-v0.18.0.json` and summarized in
[validation.md](validation.md).

Each host runs every corpus case in turn, so leave the run going; it uses
each host's ordinary model allowance.
