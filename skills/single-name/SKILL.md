---
name: single-name
description: The house method for one stock in a longview workspace - "is X cheap?", "what's the thesis on X?", "what would break it?", "should I look at X?", "re-underwrite X after the print", "set a fair value for X". Use it whenever the person asks about a single company, even casually, and before proposing a fair value, a trip level or a watchlist add for a name. Produces a dated research note, business and moat first, then valuation against fair value with the bucket's required margin of safety, the earnings-line check, the disconfirming case, and every decision-critical number verified through the longview CLI.
---

# Single name

The person wants to understand a business, not just hear a multiple. Lead with what the company does and
why it wins; valuation comes after, and the margin of safety is always stated, or its absence. You
inform; the person decides. Never frame the result as advice or a buy or sell instruction.

## 1. Load what the question needs

If the folder has no `longview.yaml`, offer to run the `setup` skill now and come back to the question
after it. From the workspace root (where `longview.yaml` is), read only:

- the name's entry in `context/watchlist.md` and its row in `context/levels.yaml`, if any;
- `context/valuation-framework.md` (buckets, required margin of safety, cost of waiting, DCF caution);
- its live notes in `research/` (check `status`; follow `superseded_by`) and any journal entry for it
  (`grep -l "ticker: SYM" journal/*.md`): a logged pass and its reopen condition shape the answer;
- `context/known-data-gaps.md` when a number looks odd.

## 2. Pull the numbers through the CLI

Run these and keep their output; they write every value to `state/evidence.jsonl`:

```
longview edgar fundamentals SYM            # 10+ years: revenue, margins, EPS, FCF, ROIC
longview valuation history SYM             # today's close, TTM EPS, P/E and its percentile in its own history
longview screen divergence SYM --years 1   # price vs earnings over the same span, point in time
longview screen divergence SYM --years 5
longview edgar filings SYM --days 120      # anything material since the last print
```

Use `longview valuation pe-at SYM --date YYYY-MM-DD` for any "the market used to pay N times" claim: a past
price divided by today's EPS is wrong. See `conventions.md` → Citing evidence for how to cite ids.

**If a command fails, say so and degrade; do not fill the gap from memory.**
- `SEC EDGAR needs a contact` (exit 2): the EDGAR, valuation and screen commands cannot run. With the
  person here, ask for a name and email (the SEC asks every program that downloads its filings for one;
  longview sends it only to sec.gov), write it as `sec_contact: "Name email"` under `data:` in
  `longview.yaml`, and re-run. In an unattended run there is no one to ask: say in one line that the
  contact is missing and carry on. Without it, read the latest 10-K and 10-Q on sec.gov and cite each
  number by link, labeled "from the filing, not in the evidence log". The P/E history, its percentile
  and the divergence class are then **unverified**: write that, and don't estimate them. A filings check
  done by hand is not a verified negative; say "checked by hand".
- Foreign filer, not in SEC's map, or EPS n/m: use home-market filings or free cash flow per share, and
  label the confidence.
- A name the tracker does not follow still has a CLI price: `longview quotes fetch SYM` prints its last
  close with an evidence id, without adding it to the tracker.
- Log every new data limitation you hit in `context/known-data-gaps.md`, with one changelog line.

## 3. The business and the moat (the bulk of the note)

Write this before touching valuation, and give it real depth:

1. **What it does and how it makes money**: segments, who pays, unit economics, what drives growth.
2. **Where it sits in the value chain** and what is unusual about it.
3. **The moat**: name the source (network effects, switching costs, cost advantage, intangibles or brand,
   efficient scale), how wide it is, and whether it is widening or eroding. Back it with evidence: ROIC
   and margins through a cycle from `edgar fundamentals`, pricing power, share stability, retention.
   "Has a moat" is not an answer.
4. **Management and capital allocation**: reinvestment runway, buybacks versus issuance, acquisitions,
   leverage. Read the 10-K's business and risk-factor sections; cite them.

## 4. Bucket and fair value

- **Bucket**: answer the framework's two questions (is the fair-value estimate reliable; does the business
  compound through the wait?). Yes and yes is Compounder; otherwise Value; split defaults to Value.
- **Fair value**: no command produces one; building it is the judgment this skill exists for, and the
  one place you do arithmetic yourself. Use owner earnings or normalized free cash flow, ROIC and the
  reinvestment runway. Show the method and every input with its source (an evidence id or a filing
  link), step by step, so it can be rechecked, and label the result as derived in this note. Numbers a
  command does produce (a P/E, a percentile, a distance to a tier, a weight) still come from the command.
  When a model says a business that might be a Compounder is 40% or more overvalued, apply the
  framework's DCF caution and a reverse DCF, then trust the rebuild, including when it says expensive.
- **Margin of safety**: price against fair value, against the bucket's requirement. The framework states
  it in words (at or near fair for a Compounder; a deep discount to mid-cycle for Value); the name's tiers
  in `context/levels.yaml`, if armed, are its numbers. Say plainly which: inside the required margin, at
  fair, or above it.
- A fair value that differs from the one in `context/levels.yaml` is a **proposal** (confirm-first).
  Never edit levels, tiers or buckets yourself.

## 5. The earnings-line check

From the two `screen divergence` runs: did price and trailing EPS move together over the same span? A
`gap` or `mild-gap` passes part 1 only. Part 2 is yours: is the earnings power durable (moat intact, no
thesis-breaking change, the drop is sentiment or rotation), or is the market front-running an earnings
decline? Call it "a dislocation to look at" or "the market knows something", and say why. `inverse` means
the multiple expanded: price ran ahead of earnings.

## 6. The disconfirming case

Argue the other side as a skeptical partner would: the strongest bear case, what makes this a value trap
or a quality failure, and two to four **observable** thesis-breakers (a margin line, a retention number,
a guidance change) that the watchlist's "What would make me wrong" can carry.

## 7. Verify, write, link

1. Every decision-critical number (price, EPS, FCF, margins, ROIC, share count, debt, every fair-value
   input) carries an evidence id or a primary-source link. List anything unverified in the note.
2. Write `research/YYYY-MM-DD-SYM-deep-dive.md` (or `-valuation-anchor.md` when the question is only the
   number) from `research/_template.md`, frontmatter per `conventions.md`, `status: active`. If it
   replaces a live note, supersede that note (a content update: just make it).
3. Use the template's sections and add three: the conclusion in two or three sentences; The business
   and the moat; **Bucket**; Valuation (with the margin of safety); **Earnings line**; **Disconfirming
   case**; What would change the view; Sources. List unverified numbers under Sources.
4. Link it from the name's watchlist entry (its valuation-anchor line; a link is a small update). If the
   name is on neither the watchlist nor the bench: when it is vetted but waiting on price, add it to the
   bench with a gets-interesting level under the bench carve-out in `AGENTS.md`, linking this note as its
   one-pager; when it is near a level worth arming, propose the watchlist and do not add it yourself.
5. Run `longview validate` and fix what it reports.

Reply with the conclusion first, the margin of safety against the required one, the one fact that would
most change the view, any bench add, any proposal awaiting confirmation, and the note's path.
