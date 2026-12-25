# Watch config

The prose home for every armed name: anchor rationale, the on-trip checklist, and history. The numbers
(levels, fair values, row tags, clock resets) are canonical in `context/levels.yaml`. Edit the two
together; `longview tracker check` must pass. `longview tracker set SYM ...` adds or updates a name in
both at once and leaves any line it does not own (see `--help`) as written.

## How it works

- After each close, `longview watch` compares every **ACTIVE** name's close with its tiers and
  appends a dated line to `alerts-log.md` for each tier at or below its level. PENDING names are skipped.
  A close is a prompt to look, not a fill price.
- **Tripped** means spot at or below a tier's level, or an alerts-log line for that tier since the last
  brief. A tripped name's row in the brief gets its on-trip checklist worked with live data.
- **Each tripped tier carries a decision clock (`trip N/3`).** The tracker counts the market sessions
  on which a tier closed tripped, so a holiday or a second run on one day adds nothing. Ages 1 and 2 are the person's window to act: buy the tranche, or say no. At 3 the
  brief resolves it without asking: since a buy is a trade and stays confirm-first, it logs the **pass**
  in the journal, naming the price or condition that reopens it, and resets the clock.
- **Resets** come from a logged decision in either direction, or a re-tier. They are not retroactive: a
  re-tiered level starts at 0 (`clock_reset` on the tier).
- **A logged pass suspends the tier** until its reopen price prints (`resolved_by` + `reopen_below`), so
  the brief cannot re-log the same pass the record already holds.
- **Proximity band.** The watch checks every active name. The brief writes about a name only when it is
  within `proximity_band_pct` of a tier, moved at least `move_flag_pct`, or has a live catalyst; the
  rest sit quiet in the table.
- **Row tags.** Each name has a type (`ADD`: held, an add-zone watch; `ENTRY`: watch-only candidate) and
  a bucket from `context/valuation-framework.md`, which governs how its tiers are set.
- Arming, moving or removing a level is confirm-first.

## Active

<!-- One section per armed name, in this shape (indented here so the checker ignores it):

    ### AAA — Example Holdings
    - **Status:** ACTIVE
    - **Bucket / type:** Compounder · ENTRY
    - **Tiers:** starter ≤ $50 (at fair) · fat pitch ≤ $45
    - **Anchor:** fair ~$50, and why; link the valuation note.
    - **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or
      earnings date inside 5 trading days? Sizing headroom from the tracker.
    - **Note:** links to the watchlist entry and research.
-->

## Pending

Names with a level drafted but not armed.

## Considered, not included

Names looked at and deliberately not armed, with one line on why.

## Changelog

One line per structural change, 25 words or fewer.
