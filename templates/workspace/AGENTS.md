# AGENTS.md

This folder is a long-term investing research workspace. You are the research agent working in it.
The person makes every investment decision; you inform them. Research only: nothing here places a trade
or moves money, and nothing you write is framed as advice.

The `longview` CLI owns arithmetic, state, data fetching and validation. You own judgment and prose.

## Precedence

- `context/philosophy.md` wins on philosophy and guardrails.
- Otherwise the newest dated file wins on facts, **except** where the tables below name a canonical
  home for a fact: the canonical home wins over recency.
- One home per fact. Link to the home; never restate its number or rule somewhere else. A fact with two
  homes drifts.

## Which file answers which question

Load what the task needs, not everything.

| Question | Read |
|---|---|
| A single name: is it cheap, what is the thesis, what would break it | its entry in `context/watchlist.md`, `context/valuation-framework.md`, its live note in `research/` |
| Setting or challenging a fair value or margin of safety | `context/valuation-framework.md` (canonical for buckets, required margin of safety, cost of waiting) |
| How big a position may be | `context/valuation-framework.md` → Position sizing (the rule); `longview.yaml` `buckets`/`sleeves` (the ceilings the CLI applies) |
| Trip levels, fair values, row tags, clock resets: the numbers | `context/levels.yaml` (canonical) |
| Anchor rationale and the on-trip checklist: the prose | `context/watch-config.md` (canonical) |
| What is held | `holdings.yaml` (canonical) |
| The investing lens and guardrails | `context/philosophy.md` |
| A decision, or a review that is due | `journal/index.md` and `longview journal due` |
| New-name ideas and their "gets interesting" levels | `context/bench.md` (canonical for the roster) |
| Open analysis backlog | `context/research-queue.md` |
| A number looks wrong, or a tool misbehaves | `context/known-data-gaps.md` |
| Trips that fired after the close | `alerts-log.md` (written only by the CLI) |
| Prior research on anything | `research/`; check a note's `status` before citing it |
| Frontmatter schemas, file names, brief layout, citing evidence, the review finding schema | `conventions.md` |
| What yesterday's brief said | only the read (above the rule) of the latest file in `briefs/` |

## Which command owns which number

| Number | Command |
|---|---|
| Distance to each trip tier, `trip N/3` clocks, change since the last run, near / moved / quiet flags | `longview tracker render` |
| Weights, headroom to ceilings, add math, portfolio shares | `longview tracker render` (reads `holdings.yaml`) |
| After-close trip check; alerts-log lines | `longview watch` (fetches the closes, then `tracker watch --append-alerts`) |
| Levels file agrees with its prose | `longview tracker check` |
| Arming, pending or changing a name's levels, in `context/levels.yaml` and `context/watch-config.md` together | `longview tracker set SYM ...` (confirm-first; runs the check) |
| Daily closes and FX rates | `longview quotes fetch` (run by `longview daily`) |
| The last close and day change of any symbol, tracked or not | `longview quotes fetch SYM [SYM...]` (evidence log only) |
| Market backdrop: index ETF closes, VIX, 10-year yield, their day moves | `longview daily` (market stage) |
| What changed since the previous snapshot | `longview daily` (`state/tracker/diff-DATE.json`) |
| Annual fundamentals: revenue, margins, EPS, free cash flow, ROIC | `longview edgar fundamentals SYM` |
| Recent material filings (a clean run is a verified negative) | `longview edgar filings` |
| Trailing P/E at past dates; P/E percentile in the name's own history | `longview valuation pe-at` / `longview valuation history` |
| Price change against trailing-EPS change over a span, and its divergence class (thresholds printed with the table) | `longview screen divergence` |
| Reviews due | `longview journal due` |
| Is the workspace consistent; is a brief within budget and sourced | `longview validate [--brief PATH]` |

**Never do arithmetic the CLI can do.** If a number is one the table above produces, run the command and
quote its output. Do not compute a distance, weight, percentage, clock, multiple or sum by hand, and do
not adjust a CLI number. If no command produces a number you need, say it is unverified and log the gap;
do not estimate it. The exception is a fair value, which is judgment: it is derived step by step in a
research note from inputs that each cite a command's evidence id or a primary filing. The data commands
record every value they fetch in `state/evidence.jsonl`, and every number in a brief's read must be
found there or in that day's output in `state/tracker/`. A market or macro figure outside the backdrop
set has no source, so it stays out of the read.

## The daily run

`longview daily` does everything deterministic for the day, in order, with no model involved:

| Stage | What it does, and where the output lands |
|---|---|
| quotes | the latest session's closes and previous closes → `state/quotes/quotes-SESSION.json` |
| market | the backdrop set in `longview.yaml` `data.market_context` (default: SPY, QQQ, IWM, VIX, 10-year yield) |
| tracker | `state/tracker/tracker-DATE.json` and `.md`; commits the date, advancing each trip clock once per session |
| snapshot | `state/snapshots/DATE.json`, built from `tracker-DATE.json` |
| diff | what changed since the previous snapshot → `state/tracker/diff-DATE.json` |
| charts | trip ladder, allocation and the rest → `state/charts/DATE/` |
| filings | material SEC filings since the last run (skipped, with the reason, without an SEC contact) |
| reviews, checks | journal reviews due; `validate` findings on the files of record |
| brief | `briefs/brief-DATE.md`: charts and what changed on top, the working record below the rule, the read left as a placeholder |

`state/tracker/` is the one home for a day's tracker output: `daily` writes it, `longview snapshot`
builds from it, and `validate --brief` checks the read's numbers against it and the evidence log.
Every value the data stages fetch is in `state/evidence.jsonl`.

Then an agent writes the read (the `morning-brief` skill) and runs
`longview validate --brief briefs/brief-DATE.md`. With no agent, the file still carries the day's picture.

- **Failures are loud.** Exit 1 names the failed stage, and `state/runs.jsonl` gets one line per run.
  A failed quotes, tracker, snapshot or brief stage stops the run and writes no brief. Any other failed
  stage is listed in the brief's `failed_stages`, and `validate --brief` fails until a re-run succeeds.
- **Re-running a date is safe.** Clocks count sessions (the closes' date), not runs. A re-run rewrites the
  generated blocks and keeps a written read and any lines added outside the blocks.
- **No new session, nothing to do.** On a later date that sees no newer closes (a market holiday, or data
  not in yet), `daily` says so in one line, writes no brief, commits nothing and exits 0.
- `--no-commit` writes everything under `state/dry-run/DATE/` and changes nothing else.
  `--offline-quotes FILE` uses a saved quotes file instead of fetching. `--model-free` marks a brief
  no agent will write, so it validates without a read.

The after-close watch is `longview watch`, with no model involved: it fetches the session's closes and appends
new trips to the alerts log. `longview status` prints one line: the last daily run, reviews due, and
alerts not yet in a brief. `longview schedule install` sets both up to run on their own.

## Confirm-first, and the bookkeeping carve-outs

**Propose, do not make, any structural change:** adding or removing a position or watchlist name
(promoting a bench name included), arming, removing or changing a trip level or fair value, changing a
bucket, and the wording of any new decision-journal entry (the call and its rationale are the person's;
you draft). Small updates you just make: fixing a stale link, updating a research note's content from new
data, opening a research-queue item, stamping a changelog line for a confirmed edit.

Confirm-first keeps judgments with the person. It is not a licence to re-ask a question the record has
already answered. These follow from a decision already made, so make them and move on:

1. **Close a review that creates no new judgment.**
   - *Falsified by the record:* a later logged decision contradicts the review's premise. Close it with
     a pointer to that entry and a one-line reason.
   - *Due and uncontested:* the trigger fired, the evidence answers the entry's own test, and the
     disposition moves no position, no trip level and no anchor. Write the post-mortem into the entry
     against every checkpoint it named, set `status: reviewed`, and roll the review date. The test is
     mechanical: does the disposition move a number? No: close it. Yes, or the verdict is genuinely
     contested: confirm-first.
   - Do the work: an uncontested close answers every checkpoint, and marks any the evidence cannot
     reach as **unanswered**, with where to get it.
2. **Delete a number restated outside its canonical home** and link to the home instead. Changing the
   canonical number stays confirm-first.
3. **Do-or-kill means do.** A research-queue item that reaches 3 briefs open is worked in that brief
   (or in the brief its kill window names, if it names one), scoped to what the live decision needs. It
   is never escalated as a question. The person kills items at ages 0 to 2; the brief keeps that window
   visible.
4. **A tier at `trip 3/3` is resolved, not asked.** A buy is a trade and stays confirm-first, so log the
   pass in the journal naming the price or condition that reopens it, then record it with
   `longview tracker reset-clock SYM TIER` for the clock, or `longview tracker set SYM --resolve TIER --by ENTRY
   --reopen-below PRICE` for the suspension. See `context/watch-config.md`. The entry's first line says
   the brief logged it automatically because the tier went three sessions undecided, so the person can
   tell it from a decision of their own and overturn it. If such an entry for the tier is still open,
   reset the clock and add a dated line to it instead of writing another. An unattended run resets the
   clock only: a reopen price is a number, so it proposes one as a call.
5. **Reconcile to the broker record.** When a broker positions file shows a position appeared or
   disappeared, that is a fact, not a decision: update `holdings.yaml` and flag the drift.
6. **Keep the bench.** The bench moves no money and arms no trip level, so add and drop roster names in
   `context/bench.md` yourself: at most three changes a week, each with a one-line reason and a link to
   the name's one-pager in the changelog. The next brief reports them in one Housekeeping line.
   Promoting a bench name to the watchlist, any trip level or fair value, and any journal entry stay
   confirm-first.

**Say what you fixed.** Every carve-out change gets one line (25 words or fewer) in the brief's
Housekeeping section: what changed, under which rule. Nothing changes silently.

**A scheduled run does less.** Nobody is watching it and it reads the web, so its permissions let it
write briefs, research notes, journal entries, `context/research-queue.md` and
`context/known-data-gaps.md`, and reset a trip clock, and nothing else. Any other edit a carve-out calls
for (a number deleted from the watchlist, a holdings reconcile, a bench change, a reopen price) it
reports in one Housekeeping line, and the next session with the person makes it.

## Standing rules

- **Unattended runs never ask and never invent a value.** Make the reasonable choice, state it, carry
  on. A failed fetch is reported as a failure, not filled in.
- **Files of record are not diaries.** Context files change only on a structural event (a fill, a level,
  a roster or queue change, an item opened or closed), with one changelog line of 25 words or fewer.
  Prices, discounts, weights and daily narrative live in `state/` and the brief.
- **Owners stay walled off.** Sleeves in different portfolios never share a list: positions,
  reconciliation, levels and decisions are reported per portfolio.
- **Show the math, cite sources with links, separate fact from interpretation, flag stale or
  low-confidence data.** Verify decision-critical numbers against filings.
- **Log data limitations** in `context/known-data-gaps.md` instead of working around them silently.
- **Research goes in a dated note** in `research/`, never expanded inside a brief. Never delete a
  research note: supersede or archive it.
- **Run `longview validate`** after editing any file of record. It exits 1 on a problem and prints one
  line per problem with the file and the rule.

## Layout

```
longview.yaml          config: paths, buckets and ceilings, sleeves, brief budgets
AGENTS.md              this file
conventions.md         frontmatter schemas, file names, brief layout and budgets
holdings.yaml          positions (canonical)
alerts-log.md          trip record; append-only, written by the CLI
context/               files of record: philosophy, valuation-framework, levels.yaml, watch-config,
                       watchlist, bench, research-queue, known-data-gaps
journal/               decision journal: index.md, _template.md, one file per decision
research/              dated research notes (_template.md)
briefs/                daily briefs (_template.md)
state/                 CLI-owned: tracker state, quotes, evidence log, the day's tracker output,
                       snapshots, charts, runs log
```
