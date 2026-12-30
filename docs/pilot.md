# Outside pilot guide

This page is for anyone piloting the kit. For 1.0 the pilot is the owner's
own, run on a fresh test repository from an outside user's point of view
(R34, gate 12 in the [1.0 criteria](compatibility.md#10-criteria)). A team
outside Aegolius Labs is still welcome to pilot it under this guide; that is a
goal after 1.0.

## Start

You need Claude Code, Python 3.11 or later, Git, and the GitHub CLI logged in.

1. Install the kit and give the login access to Projects. These run in any
   terminal:

   ```text
   claude plugin marketplace add aegolius-labs/agentic-backlog-kit
   claude plugin install agentic-backlog-kit@aegolius-labs-backlog
   gh auth refresh -s project
   ```

2. Open a clone of your repository in a new Claude Code session, and paste:

   > Set up a backlog for this repository with the backlog kit. Make sprints one
   > week long. Then ask me what I want to build, add it as backlog items, and
   > sync it to GitHub. Show me each plan before you apply it.

   If the repository already has issues, add: "Adopt the issues it already has."

3. Read each plan and approve it. A new Project takes about five: create the
   Project, add its fields and views, finish its views, add the first sprint,
   and create the issues. Adopting existing issues adds one more.

You are set up when Claude reports a converged sync and the issues are on the
Project board. After that, these are the things to ask for:

| When | Ask |
| --- | --- |
| Starting a sprint | "Plan this sprint. I have room for N effort points." |
| Picking work | "What should I work on next, and why?" |
| Something new comes up | "Add this to the backlog: ..." |
| Ending the sprint | "Sync the backlog and tell me what is left in this sprint." |

Whenever something confuses or stops you, open a
[Pilot feedback](https://github.com/aegolius-labs/agentic-backlog-kit/issues/new?template=pilot_feedback.yml)
issue. If the kit did something wrong, open a
[bug report](https://github.com/aegolius-labs/agentic-backlog-kit/issues/new?template=bug_report.yml).
The pilot is done when [these three things](#what-counts-as-success) are true.

The [quickstart](quickstart.md) shows every command behind these steps, if you
would rather run them yourself.

## What a pilot is

Your team points the kit at one of its own GitHub repositories, manages a real
backlog with it for at least one sprint, and tells us where it fell short. You
keep using GitHub exactly as you do now. The kit only adds issues, fields and
views that you have reviewed and confirmed first; it never deletes an issue and
never closes one because it stopped being listed.

## Who fits

- A noncommercial user or team that already plans work in GitHub Issues, or wants to (see Licensing below). The owner's 1.0 pilot is one person; a team outside Aegolius Labs is the stronger test.
- A repository owned by an organization or a personal account, with its
  GitHub Project owned by the same account.
- One repository. Cross-repository backlogs are out of scope for now.
- Someone who will use Claude Code as the agent host. Claude Code is the host
  1.0 is verified on; Codex and Antigravity are supported but not yet
  re-verified (see the [1.0 criteria](compatibility.md#10-criteria)). The engine
  also runs on its own from the command line.
- github.com, not GitHub Enterprise Server.

## Licensing

A pilot runs under the kit's ordinary
[PolyForm Noncommercial License](../LICENSE.md), with no separate agreement
(owner decision, 2026-10-15). That means the pilot team and its use must be
noncommercial: for example an open-source project maintained by individuals, a
student or research group, or a nonprofit. Use by or for a for-profit
organization, including evaluating the kit for one, needs a commercial license
first; see [COMMERCIAL.md](../COMMERCIAL.md). Such a team is not a pilot under
this guide.

## Timeline for an outside team

The owner's own pilot skips the calls.

| Week | You do | We do |
| --- | --- | --- |
| 0 | A 30-minute kickoff call; agree which repository and Project | Confirm your setup meets the supported configuration |
| 1 | Follow the [quickstart](quickstart.md) to a first converged sync, or adopt your existing issues with `backlog-adopt` | Answer questions within one working day |
| 1-3 | Plan and run at least one sprint with the kit: ingest new work, prioritize, plan the sprint, sync | Fix blocking defects first; ship them as patch releases |
| 3 | A 30-minute retrospective call | Write up the results with you |

## What we ask of you

- **A friction log.** Every time you were confused, blocked, surprised, or had
  to work around the kit, one Pilot feedback issue saying what happened. Rough
  notes are better than polished ones.
- **Issues** in
  [aegolius-labs/agentic-backlog-kit](https://github.com/aegolius-labs/agentic-backlog-kit/issues/new/choose),
  through its two forms: **Bug report** when the kit did something wrong, and
  **Pilot feedback** for each friction-log entry and for the retrospective.
  Pilot feedback carries the `pilot` label, so the whole log can be read back
  from one filter. Write each issue for a maintainer who has not seen your
  screen: the kit version, what you asked, what happened.
- **Plans and receipts on request.** If something went wrong, the plan JSON and
  the apply receipt under `.agentic-backlog/receipts/` let us reproduce it. They
  contain your issue titles and numbers; redact anything private before sharing.
  Never send tokens or credentials.
- **The retrospective.** Would you keep using it, and what would have to change
  for you to?

## What counts as success

A pilot succeeds when you have:

1. reached a converged sync (a fresh `sync-plan` reports zero actions) on your
   own repository without a maintainer running commands for you;
2. planned and finished at least one sprint with the kit; and
3. recorded the friction log and retrospective above.

A pilot that ends early because the kit did not fit is still useful evidence,
and is recorded as such. It does not meet the gate.

## Safety

Every write to GitHub is shown to you as a plan first and runs only after you
confirm its digest. The one exception is a plan made solely of Priority field
updates, which the kit applies after showing it. Your manifest
(`.agentic-backlog/manifest.json`) lives in your repository; generated caches and
receipts are not meant to be committed. If you stop the pilot, your issues,
Project and views stay exactly as they are and keep working without the kit.
