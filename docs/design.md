# longview design

Working title. A package that gives a person's AI agent a long-term investing research workspace: daily brief, after-close watch, idea screens, a decision journal with reviews, and a bull/bear/verifier review for new picks. Research only. It never places trades.

## Decisions

- **Surfaces:** Claude Code, Cowork and Codex from one repo. The ChatGPT app comes later through an MCP wrapper over the same functions.
- **Method:** ships one preset (quality buckets, margin-of-safety trip levels, Lynch divergence), kept in swappable files.
- **Data:** a user-maintained holdings file is the source of truth. Prices and fundamentals come from free sources. A broker connection is an optional adapter that reconciles against the holdings file.
- **v1 is done when** it reproduces the original Cowork setup's behavior, and a stranger can install it from the README.

## Shape

A Python CLI owns arithmetic, state, data fetching and validation. Skills hold judgment. Adapters hold whatever is specific to one harness.

```
src/longview/       CLI
  tracker           distance to trip, trip clocks, change since last run, sizing headroom
  data/             daily closes, FX, EDGAR fundamentals and filings, P/E as of a past date
  evidence          log of every data pull; checks a draft's numbers against the log
  snapshot          structured daily snapshot and a diff against the previous one
  validate          frontmatter, levels vs prose, append-only log, brief word budgets
  scaffold          creates a new workspace
skills/             one SKILL.md per job
presets/quality-mos/  philosophy, valuation framework, screen rules
templates/workspace/  empty workspace with AGENTS.md routing table
adapters/           claude-code (plugin, hooks, scheduler), cowork, codex
examples/           synthetic workspace
tests/
```

The user's workspace is a separate folder. Nothing personal lives in this repo.

## Jobs

| Job | Runs as |
|---|---|
| After-close watch | CLI only, no model |
| Morning brief | skill; tables come from the CLI, the model writes the read |
| Discovery screen, Lynch screen | skills |
| Single-name question | skill |
| Review of a new pick or pending decision | skill with three isolated passes (bull, bear, verifier) |
| Log a decision, close a review | skill; wording confirmed by the user |
| Setup | skill that interviews the user and fills the workspace |

Review passes each return a finding: stance, confidence, evidence ids, risks, what would change the view. Only findings return to the main agent. On a harness without subagents the passes run in sequence.

## Visuals

Charts are drawn by the CLI from the daily snapshot, never by the model, so a chart cannot disagree with the tracker. The model writes only the read.

- **Trip ladder:** one row per name, price placed against fair value and each trip tier. Replaces the distance table as the first thing seen.
- **Allocation strip:** core, active and cash for each portfolio, with each active name against its ceiling.
- **Valuation strip:** current P/E against the name's own history, as a percentile marker.
- **Since last brief:** small price lines with the nearest trip level drawn in.

Output is SVG files embedded in the markdown brief (renders in Obsidian and on GitHub) and one self-contained HTML page of the same charts for browsers and artifact-capable surfaces. Tables stay below the rule as the working record.

## Memory

- **Working:** `AGENTS.md` is a routing table. A task loads only the files it names.
- **Long-term:** files of record, one home per fact: holdings, levels, framework, watchlist, journal. They change on structural events, never on daily prices.
- **Cold:** briefs, raw inputs, snapshots, superseded research. Reached through the CLI's index and diff, never read wholesale.

## Guardrails

Enforced in the CLI so they hold on every harness; hooks call the same checks where hooks exist.

- No trade or order tooling exists in the package. Adapters deny such tools from third-party servers.
- The alerts log is written only through the CLI, which appends.
- Structural changes (positions, trip levels, new journal entries) are proposed and confirmed. Bookkeeping that follows from a recorded decision is made and reported in one line.
- A brief fails validation if a number in it is absent from the evidence log, or it exceeds its word budget.
- Unattended runs never ask and never invent a value. A failed fetch is reported as a failure.

## Taken from team07-investment-committee

Ideas reimplemented, since the originals are mostly a teammate's code in an unlicensed repo:

- evidence log plus deterministic number check
- "what would change my view" on every finding
- snapshot and diff in code for "what changed"
- hard limits win over votes (sizing ceilings are a CLI check)
- as-of dates on every fundamental, so a past multiple uses the EPS known then
- a model-free fallback: the brief's working record renders with no model

Reused directly, being the owner's own code: the Mosaic DCF scaffold, as a starting point for fair value.

Left behind: LangGraph routing, horizon-weighted voting, the technical analyst, the API and web UI, rate limits and input guards.

## Acceptance

1. Tracker parity: saved inputs from the old workspace replayed through the new tracker give identical numbers. Fixtures stay outside the repo; the test reads their location from an environment variable and skips without it.
2. Brief parity: a brief generated from the 2026-11-18 inputs carries the same calls and tracker tables as that day's brief and meets the budgets.
3. The watch runs on schedule for five weekdays with no model.
4. A clean install on another machine reaches a first brief from the README alone.

## Build order

1. Tracker port with sleeves from config, plus the parity test
2. Data layer
3. Workspace scaffold and `validate`
4. Morning brief skill with the evidence check
5. Screens
6. Review skill
7. Adapters and scheduling
8. Setup skill and README

## Open

- Quote and fundamentals sources once defeatbeta is dropped; earnings-call transcripts have no clean free source.
- Whether Cowork's sandbox permits the CLI's network calls.
- Scheduling on each harness.
- Name.
