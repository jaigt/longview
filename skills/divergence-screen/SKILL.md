---
name: divergence-screen
description: The weekly price-versus-earnings-line (Lynch divergence) screen over a longview workspace's watchlist and bench - finds names whose price fell while trailing earnings held or rose, and the reverse, then applies the two-part test (a real gap, and durable earnings power). Use it when the person asks "what's cheap against its earnings?", "any dislocations?", "run the divergence screen" or "the Lynch screen", or when the scheduled weekly divergence run fires. Writes a dated screen note that leads with what changed since last week, drops bench names whose earnings power is breaking, and proposes promotions for confirmation.
---

# Divergence screen

Over long periods a stock's price is chained to its earnings. The opportunity is a gap: price falls or
stalls while earnings hold or rise, **provided the earnings power is durable**. That proviso is the whole
edge: a falling price on genuinely falling earnings is a value trap, not a discount. So every name gets
two tests:

1. **Is there a real gap?** The CLI answers this, deterministically.
2. **Is the earnings power durable?** Moat intact, no thesis-breaking change: the sell-off is sentiment,
   macro or rotation, not the market front-running an earnings decline. This is your judgment.

Only names that pass both are dislocations. A dislocation call is a claim the person may act on: prefer
"fairly valued" to a manufactured gap.

## 1. Run the screen

```
longview screen divergence --years 1      # watchlist (levels, holdings, watchlist headings) plus bench
longview screen divergence --years 5      # the longer line, for context on any name that classes as a gap
```

The table pairs each end of the span with the trailing EPS known at that close, so a past multiple never
uses later earnings. The classes and thresholds are printed under the table; the CLI is their home, do
not restate or adjust them. Names listed as not computable keep their stated reason in your note.

If it stops with `SEC EDGAR needs a contact`, the screen cannot run without one. With the person here,
ask for a name and email (the SEC asks every program that downloads its filings for one; longview sends
it only to sec.gov), write it as `sec_contact: "Name email"` under `data:` in `longview.yaml`, and run it
again. If there is no `longview.yaml`, or it stops with `no symbols` (nothing on the watchlist or bench),
offer to run the `setup` skill now. An unattended run has no one to ask: write a one-line note naming
the gap and stop. Do not rebuild the table from web prices and memory.

## 2. Find what changed

Open the latest `research/*-divergence-screen.md`. The week-over-week delta (new gaps, closed gaps,
flipped classes) is the most valuable part of the note and goes first.

## 3. Part 2, name by name

For every `gap` and `mild-gap` name:

- Read its watchlist entry ("What would make me wrong"), its live research note and
  `longview edgar filings SYM --days 120`. Did anything break the thesis?
- Run `longview valuation history SYM`: today's multiple as a percentile of the name's own history is a
  better "is this actually cheap" read than one year-ago point. Cite the evidence id.
- Check its anchor: the fair value in `context/levels.yaml`, or the bench's gets-interesting level. **A
  dislocation call on a name with no fair value is an opinion, not a finding**: say so and open a
  research-queue item for the anchor work.
- Classify: **dislocation** (both parts pass), **conditional** (the gap is real, durability is in
  question: name the question and the date or print that answers it), or **value-trap watch**.

For `falling-earnings`: is the market right? For `inverse`: the price ran ahead of earnings; say so and
don't be fooled by a rising price. For names whose GAAP EPS is noisy (large equity-stake marks,
impairments, one-offs; see `context/known-data-gaps.md`), mark the test ill-suited and look at free cash
flow per share from `longview edgar fundamentals SYM` instead, labeled as derived.

A feed's "forward EPS" is usually next fiscal year, not the next twelve months. If you use one, check it
against the company's own guidance and label it; otherwise stay with trailing.

## 4. The note

Write `research/YYYY-MM-DD-divergence-screen.md` (`type: screen`, `tickers: []`, `status: active`,
`supersedes` the previous screen, which you mark `superseded` with `superseded_by`):

1. **What changed since last week**, first.
2. **Scoreboard**: the CLI table, pasted as printed, with its legend.
3. **Passes both parts**, **Conditional**, **Fails or inverse**, **Tracking**, **Not computable**: one or
   two lines per name, fact separated from interpretation, each number cited.
4. **Anchor check**: every dislocation or conditional name against its fair value or bench level.
5. **Bottom line**: the two to four names most worth attention and why, framed as margin of safety
   against price. Considerations, never advice.

Do not edit theses, levels or the watchlist from this screen; a screen run is not a structural event.

## 5. Bench changes and proposals

Make these yourself: drop a bench name whose earnings line is breaking and whose durability fails part
2, under the bench carve-out in `AGENTS.md` (a one-line reason and the one-pager link); open a
research-queue item for the anchor of an un-anchored dislocation, and for the decision-grade anchor work
on a bench name that passes both parts near its gets-interesting level. Promotion to the watchlist, and
any trip level or fair value, wait for the person: propose them.

Run `longview validate`. Reply with the delta, the dislocations (or "none"), the bench changes and queue
items, and the proposals.
