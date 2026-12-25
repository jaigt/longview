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

### MSFT — Microsoft
- **Status:** ACTIVE
- **Bucket / type:** Compounder · ADD
- **Tiers:** starter ≤ $492 (at fair) · fat pitch ≤ $443
- **Anchor:** fair ~$492: 25.7x (1-year median trailing P/E) × $19.16 (TTM diluted EPS); 3y/5y medians of 33-35x were the AI-boom multiple before capex cut FCF margin from 30% to 20%
- **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or earnings date inside 5 trading days? Sizing headroom from the tracker.

### COST — Costco Wholesale
- **Status:** ACTIVE
- **Bucket / type:** Compounder · ADD
- **Tiers:** starter ≤ $855 (at fair) · fat pitch ≤ $770
- **Anchor:** fair ~$855: 39.0x (10-year median trailing P/E) × $21.92 (TTM diluted EPS); 5-year median 47.8x would give $1,048
- **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or earnings date inside 5 trading days? Sizing headroom from the tracker.

### V — Visa
- **Status:** ACTIVE
- **Bucket / type:** Compounder · ADD
- **Tiers:** starter ≤ $388 (at fair) · fat pitch ≤ $349
- **Anchor:** fair ~$388: 31.5x (5-year median trailing P/E) × $12.33 (TTM diluted EPS)
- **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or earnings date inside 5 trading days? Sizing headroom from the tracker.

### JPM — JPMorgan Chase
- **Status:** ACTIVE
- **Bucket / type:** Value · ADD
- **Tiers:** starter ≤ $205 · fat pitch ≤ $179
- **Anchor:** fair ~$256: Mid-cycle: 12.8x (10-year median trailing P/E) × $20.02 (FY2025 diluted EPS, below the $23.84 TTM); tiers 20% and 30% below
- **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or earnings date inside 5 trading days? Sizing headroom from the tracker.

### AAPL — Apple
- **Status:** ACTIVE
- **Bucket / type:** Compounder · ENTRY
- **Tiers:** starter ≤ $285 (at fair) · fat pitch ≤ $256
- **Anchor:** fair ~$285: 31.8x (5-year median trailing P/E) × $8.97 (TTM diluted EPS)
- **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or earnings date inside 5 trading days? Sizing headroom from the tracker.

### SPGI — S&P Global
- **Status:** ACTIVE
- **Bucket / type:** Compounder · ENTRY
- **Tiers:** starter ≤ $453 (at fair) · fat pitch ≤ $408
- **Anchor:** fair ~$453: 27.7x (1-year median trailing P/E) × $16.36 (TTM diluted EPS); TTM may include a unit spun off 2026-07-01; 10-year median 32.3x would give $528
- **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or earnings date inside 5 trading days? Sizing headroom from the tracker.

### BRK.B — Berkshire Hathaway
- **Status:** ACTIVE
- **Bucket / type:** Compounder · ADD
- **Tiers:** starter ≤ $535 (at fair) · fat pitch ≤ $482
- **Anchor:** fair ~$535: Two-column $510–553 (investments net of debt, ± deferred tax, + 15x annualized after-tax operating earnings) and 1.5x Sep-30 book of $358.37; see research/2026-12-24-BRK.B-deep-dive.md
- **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or earnings date inside 5 trading days? Sizing headroom from the tracker.

## Pending

Names with a level drafted but not armed.

### NVDA — NVIDIA
- **Status:** PENDING
- **Bucket / type:** Value · ENTRY
- **Tiers:** none yet: EPS rose from $1.19 to $9.31 in three years; no cycle at this scale to set mid-cycle value from. Run single-name first.

## Considered, not included

Names looked at and deliberately not armed, with one line on why.

## Changelog

One line per structural change, 25 words or fewer.
