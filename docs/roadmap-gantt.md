# Agentic Backlog Kit roadmap projection

**Generated. Do not edit by hand.** Regenerate with `abk gantt --offline --lanes 1 --days-per-effort 2`.

- Projection start: `2026-09-18`
- Projected finish: `2026-10-23`
- Scheduled items: 6
- Duration basis: 2 day(s) per effort point
- Parallel lanes: 1
- Critical path: `R12`

This is a **projection, not an estimate**. Durations come from effort
points multiplied by one declared factor, and order comes from the
dependencies the backlog already declares. There is no velocity history,
no assignment, and no calendar of working days behind these dates.

```mermaid
gantt
    title Agentic Backlog Kit roadmap projection
    dateFormat YYYY-MM-DD
    axisFormat %b %d

    section Production readiness - usable by a team other than ours
    R34 - Pilot the kit as an outside user would :R34, 2026-09-18, 6d
    section Continuous - dogfooding and evidence
    R36 - Dogfood every release on the kit's own backlog :active, R36, 2026-09-24, 2d
    section R31 - Re-verify agent behavior on the current release in...
    Re-run the installed-plugin evaluation in Codex on the cu... :S-R31-1, 2026-09-26, 6d
    Run the installed-plugin evaluation in Antigravity on the... :S-R31-3, 2026-10-02, 6d
    Re-run the Claude Code evaluation on the 1.0 candidate :S-R31-4, 2026-10-08, 6d
    section Unscheduled - portfolio scale
    R12 - Support multi-repository portfolio planning :R12, 2026-10-14, 10d
```

## Not scheduled

| Item | Why |
| --- | --- |
| `EPIC-CONT` | type 'Epic' groups work its children carry |
| `EPIC-OPS` | type 'Epic' groups work its children carry |
| `EPIC-PLAN` | type 'Epic' groups work its children carry |
| `EPIC-PROD` | type 'Epic' groups work its children carry |
| `EPIC-UNSCHED` | type 'Epic' groups work its children carry |
| `EPIC-V010` | type 'Epic' groups work its children carry |
| `EPIC-V011` | type 'Epic' groups work its children carry |
| `EPIC-V012` | type 'Epic' groups work its children carry |
| `EPIC-V020` | type 'Epic' groups work its children carry |
| `EPIC-V030` | type 'Epic' groups work its children carry |
| `EPIC-V040` | type 'Epic' groups work its children carry |
| `GH-63` | already complete: status 'Done' |
| `INIT-ABK` | type 'Initiative' groups work its children carry |
| `R01` | already complete: status 'Done' |
| `R02` | already complete: status 'Done' |
| `R03` | already complete: status 'Done' |
| `R04` | already complete: status 'Done' |
| `R05` | already complete: status 'Done' |
| `R06` | already complete: status 'Done' |
| `R07` | already complete: status 'Done' |
| `R08` | already complete: status 'Done' |
| `R09` | already complete: status 'Done' |
| `R10` | type 'Feature' groups work its children carry |
| `R11` | type 'Feature' groups work its children carry |
| `R13` | already complete: status 'Done' |
| `R14` | type 'Feature' groups work its children carry |
| `R15` | type 'Feature' groups work its children carry |
| `R16` | type 'Feature' groups work its children carry |
| `R17` | already complete: status 'Done' |
| `R18` | already complete: status 'Done' |
| `R19` | already complete: status 'Done' |
| `R20` | type 'Feature' groups work its children carry |
| `R21` | type 'Feature' groups work its children carry |
| `R22` | type 'Feature' groups work its children carry |
| `R23` | already complete: status 'Done' |
| `R24` | already complete: status 'Done' |
| `R25` | already complete: status 'Done' |
| `R26` | already complete: status 'Done' |
| `R27` | already complete: status 'Done' |
| `R28` | type 'Feature' groups work its children carry |
| `R29` | type 'Feature' groups work its children carry |
| `R30` | type 'Feature' groups work its children carry |
| `R31` | type 'Feature' groups work its children carry |
| `R32` | already complete: status 'Done' |
| `R33` | type 'Feature' groups work its children carry |
| `R35` | type 'Feature' groups work its children carry |
| `R37` | already complete: status 'Done' |
| `R38` | already complete: status 'Done' |
| `R39` | already complete: status 'Done' |
| `R40` | already complete: status 'Done' |
| `S-R10-1` | already complete: status 'Done' |
| `S-R10-2` | already complete: status 'Done' |
| `S-R10-3` | already complete: status 'Done' |
| `S-R10-4` | already complete: status 'Done' |
| `S-R11-1` | already complete: status 'Done' |
| `S-R11-2` | already complete: status 'Done' |
| `S-R11-3` | already complete: status 'Done' |
| `S-R11-4` | already complete: status 'Done' |
| `S-R14-1` | already complete: status 'Done' |
| `S-R14-2` | already complete: status 'Done' |
| `S-R15-1` | already complete: status 'Done' |
| `S-R15-2` | already complete: status 'Done' |
| `S-R15-3` | already complete: status 'Done' |
| `S-R15-4` | already complete: status 'Done' |
| `S-R16-1` | already complete: status 'Done' |
| `S-R16-2` | already complete: status 'Done' |
| `S-R20-1` | already complete: status 'Done' |
| `S-R20-2` | already complete: status 'Done' |
| `S-R21-1` | already complete: status 'Done' |
| `S-R21-2` | already complete: status 'Done' |
| `S-R21-3` | already complete: status 'Done' |
| `S-R22-1` | already complete: status 'Done' |
| `S-R22-2` | already complete: status 'Done' |
| `S-R28-1` | already complete: status 'Done' |
| `S-R28-2` | already complete: status 'Done' |
| `S-R28-3` | already complete: status 'Done' |
| `S-R29-1` | already complete: status 'Done' |
| `S-R29-2` | already complete: status 'Done' |
| `S-R30-1` | already complete: status 'Done' |
| `S-R30-2` | already complete: status 'Done' |
| `S-R31-2` | already complete: status 'Done' |
| `S-R33-1` | already complete: status 'Done' |
| `S-R33-2` | already complete: status 'Done' |
| `S-R35-1` | already complete: status 'Done' |
| `S-R35-2` | already complete: status 'Done' |
| `S-R35-3` | already complete: status 'Done' |
