# Valuation framework

How fair value and margin of safety are set, and how big a position may be. This file is canonical for
the rules: buckets, required margin of safety, cost of waiting, the two kinds of pass, and position
sizing. Per-name numbers live in `context/levels.yaml`; the ceilings the CLI applies live in
`longview.yaml` under `buckets:` and must match the sizing table below.

## The core principle: required margin of safety scales inversely with quality

Graham's margin of safety was a discount that protects against a bad or unknowable business. For a
wonderful, predictable business, the durability of compounding is itself the margin of safety: the
business grows into and past the price, and intrinsic value compounds while you hold. Demanding a deep
discount on such a business is a category error. It guarantees you never buy your best ideas, because
quality rarely goes on deep sale.

So the required discount is not one number. It scales with how wonderful and how predictable the
business is.

## Two buckets

**Compounder: wonderful and predictable. Buy at or near fair, and scale in.**
Durable moat, high return on capital, a long reinvestment runway, a narrow range of outcomes
(toll-booth franchises, embedded-workflow annuities, dominant networks).

- **Starter tier at fair value.** A wonderful business at a fair price is a buy, not a wait.
- **Scale in.** A fixed tranche at or near fair, adding on weakness, instead of waiting for one perfect
  price.
- **Fat-pitch tier about 10% below fair,** for a bigger add if the market offers a dislocation. Do not
  set it below prior crisis lows: a level the business rarely prints is a way of never buying.
- **The bar is fair, not cheap at any multiple.** Fair value must be defensible, not the crowded
  quality multiple at a market top. Compounder means a small or zero required discount, not ignoring
  price.

**Value: cyclical, levered, or thesis on trial. Deep discount to mid-cycle.**
The estimate itself is unreliable, mean reversion can be brutal, or the thesis has unproven points.

- Require a deep discount to mid-cycle or normalized earnings, with the fat pitch at a genuine scare.
- A falling price on a degrading business is a value trap, not a discount: intrinsic value is falling
  with the price. Entry stays conditional on the thesis holding.

**Which bucket?** Ask two questions: is the fair-value estimate reliable, and does the business compound
through the wait? Yes and yes: Compounder. Otherwise: Value. When genuinely split, default to Value until
the proof points clear, then promote (a bucket change is confirm-first).

## Cost of waiting

Waiting for a discount that never comes is not free. On a compounder, sitting in cash forfeits the
spread between its compounding and cash, and needs a drop quality names rarely deliver. An overpayment
shows up in the P&L; a missed compounder is silent, so a process without this line is biased toward
inaction.

- **Every deliberate pass or hold-no-add on a Compounder carries a cost-of-waiting line** in its journal
  entry: forgone total return against the broad index since the decision. The index is the hurdle, not
  cash.
- **Split the ledger at a rule change.** When the rule that governed a decision changes, report the
  ledger in periods split at that date and name the rule in force in each row. One running number since
  the decision blends two regimes and makes a retired rule look like a live problem.
- **Don't re-legislate a fixed bug.** A cost that accrued entirely under a retired rule is evidence the
  change worked, not a mandate for further loosening.
- **Sub-annual readings are noise.** Report the line always; act on it only over long windows (about a
  year or more, many decisions) that can tell a biased process from a lucky tape.
- **A portfolio-construction constraint is not waiting.** No cash without a sale, a position already at
  its ceiling, a per-name cap: these are arithmetic, fixed by cash or time, not conviction. Name them as
  constraints and keep them out of the cost-of-waiting line.

## "Won't own" and "own only cheaper"

- **Won't own:** failed the quality or thesis bar. A lower price is not a reason to revisit.
- **Own only cheaper:** passed a wonderful business purely on price. If the discount never comes, an
  indefinite wait is a permanent no in disguise. Convert the wait into a scale-in-at-fair plan instead
  of a single crash-only level.

Tag every pass with which one it is (`pass_type` in the journal entry).

## Compounder DCF caution

A point-estimate DCF with a harsh terminal fade (a low terminal growth rate, a high discount rate, an
aggressive capex charge) can understate a durable compounder by truncating the reinvestment runway that
is the whole thesis. When a model says a wonderful franchise is 40% or more overvalued, suspect the
assumptions and rebuild with an explicit reinvestment lens: return on incremental capital times the
reinvestment rate, a gentler multi-stage fade, capex split into maintenance and growth, and a
sum-of-parts where a capital-light core sits beside a capital-heavy arm. Cross-check with a reverse DCF.

Then trust the rebuild. A careful rebuild can still conclude a wonderful business is expensive. The
caution is against unreasonable inputs (a discount rate derived from a trailing market return, a hard
fade on a grower), not a licence to rationalize any price.

## Position sizing by bucket

The unit is the sleeve's ceiling base: its active positions plus cash, not the whole account. Index
ballast (core positions) is the diversifier and is excluded, so a limit cannot stretch as the ballast
drifts. The CLI applies these ceilings from `longview.yaml`.

| | Compounder | Value |
|---|---|---|
| Add ceiling at or below fair (starter tier) | 20% | 5-8% (a starter tranche) |
| Add ceiling at a fat-pitch tier (hard) | 25% | 10% |
| A drifted weight above the ceiling | Never forces a trim. The ceiling gates adds. | Review the thesis, not the weight; trim only on a thesis call. |

1. **Concentration is earned by predictability,** never by a cheap multiple on a cyclical. A risky name
   sized like a high-conviction one is the sizing error to flag.
2. **Factor check at about 50%.** Name ceilings miss the concentration that bites: many names on one macro
   driver. When an add would take one factor above about half of the sleeve, the brief says it
   concentrates rather than diversifies. A flag, not a cap, but on the record before the add.
3. **A sleeve with its own mandate** (another owner's money, dollar bounds) is governed by that mandate,
   written in its own context file, not by this table.
4. **A ceiling is a portfolio-construction constraint.** Name it as one and keep it out of the
   cost-of-waiting line.

## Changelog

Changes to this file are structural: proposed and confirmed first. One line each, 25 words or fewer.
