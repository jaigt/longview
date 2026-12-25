# longview

[![tests](https://github.com/jaigt/longview/actions/workflows/tests.yml/badge.svg)](https://github.com/jaigt/longview/actions/workflows/tests.yml)

longview gives your AI agent a long-term investing research workspace: a folder of plain files holding
your holdings, a watchlist with fair values and trip levels, a decision journal and dated research
notes. A command-line tool does the arithmetic, fetches prices and SEC filings, keeps a log of every
number it fetched, and checks the agent's writing against that log. The agent supplies the judgment
through skills for Claude Code and OpenAI Codex, with an untested build for Claude Cowork. It is for
research only: nothing in it places or simulates a trade.

![A trip ladder: each watched name's price against its fair value and trip levels](examples/sample-workspace/state/charts/2026-12-24/trip-ladder.svg)

The chart is from [a sample brief](examples/sample-workspace/briefs/brief-2026-12-24.md), written by the
setup and morning-brief skills for an invented two-account portfolio. The whole
[sample workspace](examples/sample-workspace) is in this repository.

## What a daily brief looks like

A brief is one markdown file per weekday, `briefs/brief-YYYY-MM-DD.md`. At the top, drawn by the CLI and
never by the model: a trip ladder chart (each name's price placed against its fair value and trip
levels), an allocation strip per portfolio, a short "what changed since the last brief" list and one
line of market backdrop. Below that the agent writes the read: **Your calls today**, a numbered list of
the decisions you face, each with the number that drives it and a link to the case, or the single line
"No calls today"; then **What moved**, a few sentences on only the names that tripped, came near a level
or moved. Under a horizontal rule sits the working record: the tracker tables, new SEC filings, reviews
due and workspace checks. A quiet day's read fits in a minute. `longview validate --brief` fails a
brief whose read cites a number that is not in the evidence log, or that runs over its word budget.

## Install

Every surface needs [uv](https://docs.astral.sh/uv/getting-started/installation/), which also fetches
a suitable Python (3.11 or newer) if you lack one.

### Claude Code

```
claude plugin marketplace add jaigt/longview
claude plugin install longview@longview
```

(or, inside a session, `/plugin marketplace add jaigt/longview` and `/plugin install longview@longview`).

This gives you the seven skills (`/longview:setup`, `/longview:morning-brief` and the rest), the hooks
below, and the `longview` command inside Claude Code sessions. The plugin runs its own copy of the CLI
through uv, so the skills and the CLI are always the same version. The first command takes about a
minute while uv builds its environment; later ones start at once. Update with
`claude plugin marketplace update longview` and `claude plugin update longview@longview`.

The hooks act only when the session's folder, or the file being edited, is inside a longview workspace
(a folder with `longview.yaml`). Elsewhere they exit without starting anything.

- After every edit to a file in a workspace, `longview validate` runs and any problem goes back to
  Claude to fix.
- A tool from any MCP server that places or simulates trades (names like `execute_buy`, `execute_sell`,
  `run_rebalance`, `create_portfolio`, `place_order`) is refused. Read-only tools such as
  `get_portfolio` pass.
- At session start you see one line: the last daily run and its result, reviews due, and trip alerts
  not yet in a brief.

### The CLI on its own (scheduling, Codex, your terminal)

The scheduled jobs and Codex need a `longview` that stays put when the plugin updates:

```
uv tool install "longview[yfinance] @ git+https://github.com/jaigt/longview"
```

Update it later with `uv tool upgrade longview`. From a local clone, use
`uv tool install "longview[yfinance] @ ./longview"` instead.

### OpenAI Codex

Install the CLI as above, clone this repository, then link the skills into Codex's skills folder:

```
git clone https://github.com/jaigt/longview
longview/adapters/codex/install.sh            # links into ~/.agents/skills as longview-*
```

Add `--dry-run` to see what it would do, `--dest WORKSPACE/.agents/skills` to make the skills available
in one workspace only, `--copy` to copy instead of linking, and `--uninstall` to remove them. Start
Codex inside your workspace folder; it reads the workspace's `AGENTS.md` on its own.

What differs in Codex:

- There are no hooks. Run `longview validate` after editing files of record (the skills already say so).
- Codex's sandbox blocks the network by default, so `longview daily`, `watch`, `quotes`, `edgar`,
  `valuation` and `screen` fail inside it. Allow network access for the workspace in your Codex
  configuration, or run those commands in your own terminal and let Codex read the results.
- The skill names (`setup`, `review` and so on) are not namespaced in Codex and can sit next to other
  skills of the same name.
- The review skill's three isolated passes use subagents where the harness offers them and run in
  sequence otherwise; Codex's subagent support has not been tested with it.

### Claude Cowork

This build has not been run inside Cowork yet. Cowork does not install plugins that carry a `bin/`
folder, so it gets its own build: the same skills, a wheel of the CLI, and a `longview-cli` skill that
installs that wheel inside the session.

```
uv run python adapters/cowork/build.py        # writes dist/longview.plugin
```

Upload `dist/longview.plugin` in Cowork, then ask Claude to "set up longview". Whether Cowork's sandbox
can reach Yahoo Finance and the SEC is not yet known; the `longview-cli` skill runs a check that tells
you (see `adapters/cowork/CHECKLIST.md`).

## Quickstart: a first brief in five minutes

1. Install uv and the Claude Code plugin (above).
2. Make a folder for your workspace and open Claude Code in it:
   ```
   mkdir ~/investing && cd ~/investing && claude
   ```
3. Type `/longview:setup`. It runs `longview init`, then asks only what it cannot work out: your
   accounts and whose money each is, your holdings (read from a connected broker tool, typed, or pasted
   from an export), the contact string the SEC asks for, and the names you want watched. It proposes
   fair values and trip levels for those names in one table for you to confirm. For a first run you can
   give one account, a few holdings and one name, and skip the rest.
4. Type `/longview:morning-brief`. The agent runs `longview daily` (prices, the tracker, filings, the
   charts and the working record), writes the read, and runs `longview validate --brief` until the
   brief passes.
5. Open `briefs/brief-YYYY-MM-DD.md` in any markdown viewer (Obsidian and GitHub show the charts), or
   `state/charts/YYYY-MM-DD/charts.html` in a browser.

## Commands

| Command | What it does |
|---|---|
| `longview init [DIR] [--preset P]` | Create a workspace from the template and a method preset |
| `longview validate [--brief PATH]` | Check the files of record (and a brief's budgets and numbers); exit 1 on problems |
| `longview daily [--no-commit]` | The day's model-free run: quotes, market backdrop, tracker, snapshot, diff, charts, filings, reviews, checks, and the brief's working record |
| `longview watch [--dry-run]` | After the close: fetch closes and append any new trip to `alerts-log.md` |
| `longview status` | One line: last daily run and its result, reviews due, alerts not yet in a brief |
| `longview quotes fetch [SYM ...]` | Closes for the tracker's names, or for any symbols you name (recorded as evidence only) |
| `longview tracker render\|watch\|check\|symbols\|clock` | The margin-of-safety tracker: distances to trip levels, trip clocks, sizing headroom |
| `longview tracker set SYM ...` | Arm, change or park one watched name, or suspend/reopen a tier (`--resolve`/`--unresolve`): writes `context/levels.yaml` and its `context/watch-config.md` section together |
| `longview tracker reset-clock SYM TIER [--on DATE]` | Restart one tier's trip clock after a logged decision |
| `longview edgar fundamentals SYM` / `edgar filings` | Ten-plus years of annual fundamentals from SEC XBRL; recent material filings |
| `longview valuation pe-at SYM --date D` / `valuation history SYM` | Trailing P/E with the EPS known at each date; today's P/E as a percentile of its own history |
| `longview screen divergence [SYM ...]` | Price change against trailing-EPS change over the same span, classified |
| `longview snapshot` / `snapshot diff` / `charts` | The structured daily snapshot, what changed, and the SVG and HTML charts |
| `longview journal due` | Decision-journal reviews that are due |
| `longview schedule install\|run\|permissions` | Unattended runs (below) |

Exit codes: 0 ok, 1 a data failure or problems found, 2 a configuration or usage error.

## Scheduling

Two jobs run from your computer's own scheduler: the morning brief on weekday mornings, and the
model-free `longview watch` after the US close. From inside your workspace:

```
longview schedule install                       # prints the files it would write; changes nothing
longview schedule install --morning 07:00 --load
```

It writes launchd agents on a Mac (`~/Library/LaunchAgents`), systemd user timers on Linux
(`~/.config/systemd/user`), or a crontab fragment (`--platform cron`). `--load` then loads them with
`launchctl` or `systemctl --user`, replacing a schedule already loaded, and prints the lines that
remove it. With `--write` instead it only writes the files and prints the load commands for you to
run. It never edits your crontab: for cron, paste the lines from the file it writes.

- **Time zones.** `--morning` is your local time. `--watch` (default 16:30) is in `--market-tz`
  (default America/New_York) and is converted to your local time and weekdays when you install. If
  your zone changes its clocks on different dates from New York, re-run install after the change.
- **Overlap.** Every job takes a lock on the workspace (`state/schedule.lock`); a job that cannot get it
  within 15 minutes gives up and reports a failure.
- **Logs.** Each run writes `state/logs/YYYY-MM-DD-JOB.log` (kept 60 days) and a line in
  `state/runs.jsonl`.
- **Failures.** A failed job shows a desktop notification (macOS, or `notify-send` on Linux), and the
  next Claude Code session in the workspace opens with it in the status line. A failed fetch is never
  filled in.
- **Missed runs.** launchd and systemd (`Persistent=true`) run a job missed during sleep once on wake;
  cron does not.
- **Holidays.** On a day with no new market session the morning job writes no brief and no trip clock
  advances: clocks count sessions, not runs.

### The morning brief, unattended (Claude Code)

The morning job runs `longview daily`, then, if `claude` is on your PATH at install, a headless
Claude Code run of the morning-brief skill that writes the read, then `longview validate --brief`, so an
unfinished brief shows up as a failure. Install prints which it chose. Claude Code is the only agent
supported today. `--agent off` schedules the tables only; `--agent PATH` names a `claude` off your PATH.

The run never bypasses permission checks. `--permission-mode dontAsk` denies any tool call that is
not allowed instead of asking. The rules follow your `longview.yaml` paths (`longview schedule
permissions` prints them):

- allowed: the `longview` commands the brief uses (`daily`, `validate`, `status`, `journal due`,
  `tracker check|symbols|render|reset-clock`, `edgar`, `valuation`, `screen`, `quotes fetch`,
  `snapshot diff`), edits under `briefs/`, `research/` and `journal/` and to the research queue and
  known data gaps, WebSearch to say why a name moved, and sec.gov pages (`--no-web` denies both);
- denied: `longview init`, `tracker set`, `tracker clock`, `tracker render --commit` or `--json`,
  `--accept-alerts-log` and `schedule`; edits to the other context files, holdings, `longview.yaml`,
  `alerts-log.md`, `conventions.md`, `state/` and any `CLAUDE.md`, `AGENTS.md` or `.claude/`, so a
  page read on the web cannot change a number or the rules later sessions read.

Deny rules win over any allow, your own included, and the CLI refuses the denied commands itself
during the run (`LONGVIEW_UNATTENDED`). Two limits remain: `dontAsk` allows reads and read-only shell
commands, and your own `~/.claude/settings.json` allow rules apply too, so keep those narrow.
Each run uses your Claude account like any other session.

## Changing the method

The method is a preset: a philosophy, a valuation framework, and the sizing ceilings in
`longview.yaml`. longview ships one, `quality-mos` (quality buckets, margin-of-safety trip levels,
the Lynch divergence screen). There are two ways to change it:

- **For one workspace:** edit `context/philosophy.md` and `context/valuation-framework.md`, and keep
  the framework's sizing table equal to the `buckets:` ceilings in `longview.yaml`. The setup skill
  walks you through this.
- **As a reusable preset:** copy `presets/quality-mos/` to a folder of your own, edit its files, and
  create workspaces from it with `longview init DIR --preset PATH/TO/FOLDER`. `preset.yaml` maps each
  preset file onto its place in the workspace.

The skills read the method from the workspace files, so they follow whichever preset you chose.

## Optional: a market-data MCP server

The `financial-mcp-server` package (a yfinance-backed MCP server) can sit alongside longview. Its
scanners (gap movers, volume leaders, anomalies) and market-regime tools are useful in conversation and
in the weekly screens:

```
pipx install financial-mcp-server
claude mcp add financial -- financial-mcp
```

Its paper-trading tools (such as `execute_buy`, `execute_sell`, `run_rebalance` and
`create_portfolio`) are refused by the plugin's hook inside a longview workspace. Numbers it returns are
not in longview's evidence log, so they cannot appear in a brief's read; cite them in research notes
with their source.

## Terms and limits

- longview is for research and education. It is not investment advice, and it does not place, route
  or simulate trades. Every decision is yours.
- Prices come through [yfinance](https://github.com/ranaroussi/yfinance), an unofficial interface to
  Yahoo Finance. Yahoo's terms restrict automated access, and the interface can break or be rate-limited
  without notice. Whether your use is permitted is for you to judge. The price provider interface
  (`src/longview/data/prices.py`) is the place to plug in another source; a provider is one class.
- The SEC asks every program that downloads from EDGAR to identify itself with a contact string (a name
  and email). longview sends it only to sec.gov with filing requests. It lives in your own
  `longview.yaml` or the `LONGVIEW_SEC_CONTACT` environment variable and never leaves your machine
  otherwise.
- No free source of earnings-call transcripts that permits this use is included.
- All data stays in your workspace folder. longview has no server and sends nothing anywhere except
  the requests to Yahoo Finance and the SEC described above. A scheduled or interactive agent run
  sends what any Claude Code session sends to Anthropic, and with web search on (the scheduled default;
  `--no-web` turns it off) its search queries, which can name your tickers, go to the search provider.
