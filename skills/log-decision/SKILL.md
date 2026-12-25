---
name: log-decision
description: Drafts and saves decision-journal entries in a longview workspace, and closes reviews that are due. Use it whenever the person says they bought, sold, added, trimmed, are holding, or are passing on a name ("log it", "I passed on X", "I bought X today", "record that I'm holding"), when a decision follows a review or a trip, and when `longview journal due` lists a review or the person asks for a post-mortem. The wording of a new entry is always confirmed with the person before it is saved.
---

# Log a decision

The journal is the accountability record: what was done, why, what would prove it wrong, and later
whether it was right. Passes count; a deliberate no at a price has a track record too. The call and its
rationale are the person's; you draft, they confirm. The frontmatter schema and file name are in
`conventions.md` → Decision-journal entries.

## A. A new entry

**1. Pin down the decision.** Ticker, action (`buy`, `sell`, `add`, `trim`, `hold` or `pass`), sleeve
(a key from `longview.yaml`), date, and for a fill the shares and price. Restate it in one line and ask
for anything missing. Never infer a trade that the person has not stated.

**2. Gather the record.** The name's watchlist entry, its live research note, its row in
`context/levels.yaml`, and the numbers from the CLI:

```
longview tracker render --quotes state/quotes/quotes-DATE.json --json SCRATCH/tracker.json   # weight, headroom; no --commit
longview valuation pe-at SYM --date DECIDED                       # close, TTM EPS and P/E at the decision
```

Tracker numbers have no evidence ids; cite the saved output (see `conventions.md` → Citing evidence). If
`valuation` stops with `SEC EDGAR needs a contact` and the person is here, ask for a name and email (the
SEC asks every program that downloads its filings for one; longview sends it only to sec.gov), write it
as `sec_contact: "Name email"` under `data:` in `longview.yaml`, and re-run. Unattended, or for any
other failure (no quotes), write what is missing as "not available at decision" rather than estimating
it.

**3. Draft from `journal/_template.md`** as `journal/YYYY-MM-DD-SYM-action.md`, replacing every `{{...}}`:

- **Size**: shares and amount, and the weight against the bucket ceiling from the tracker. For a pass,
  the size that would have been deployed. Name a portfolio-construction constraint (no cash, a ceiling
  already reached) as a constraint, not as a price judgment.
- **Thesis**: two to four sentences in the person's own words. Ask for them, or draft and ask them to
  rewrite. Link the research note for the full case.
- **What would make me wrong**: specific, observable thesis-breakers.
- **Valuation at decision**: price, multiple, the fair-value anchor and the margin of safety or its
  absence, each with an evidence id or a note link; the bucket.
- **For a pass**: `pass_type` in the frontmatter, `wont-own` (a quality or thesis failure; a lower price
  does not reopen it) or `own-only-cheaper` (a price-only pass on a good business), and the **reopen
  condition**: a price, an event, or both. An own-only-cheaper pass on a Compounder should name a
  scale-in-at-fair plan, not only a crash level.
- **Cost of waiting** (a pass or hold-no-add on a Compounder): the baseline for the forgone-return line,
  the name's close and the broad index's close on the decision date, from the CLI where available. If
  the index close is not in the evidence log, name the index and the date so the first review can pull
  both.
- **Review**: the date and the trigger (a print, an event, a set interval), and the two or three
  checkpoints whose answers will settle whether the thesis held.

**4. Confirm the wording.** Show the draft in full and ask: "Save this as written, or change anything?"
Save only on a clear yes. An unattended run never saves a new entry, except the `trip 3/3` carve-out in
`AGENTS.md`, which the daily brief handles.

**5. Save and do the bookkeeping that follows from it.** Each gets one line in your reply saying what
changed:

- Add a row to the decision log in `journal/index.md` (Decided, Ticker, Action, Sleeve, link to the entry).
- A reported fill: update `holdings.yaml` (shares, cost basis) and the watchlist (Holdings or Closed
  positions), with one changelog line. Show the holdings change in the confirmation in step 4.
- A pass on a tripped tier with a price reopen: set `resolved_by: "[[entry]]"` and `reopen_below` on that
  tier in `context/levels.yaml`. A decision that resets a trip clock: `clock_reset` on the tier.
- A decision that closes further adds in a sleeve: add the sleeve to the name's `no_add`.

Then run `longview validate` and `longview tracker check`, and fix what they report.

## B. Closing a review that is due

Run `longview journal due`. For each entry listed:

1. Read the entry's checkpoints and trigger. Gather the evidence for each: the print or filing
   (`longview edgar filings SYM`, `longview edgar fundamentals SYM`), the price, and for a Compounder pass
   or hold-no-add the cost of waiting against the index since the decision, split at any change of the
   governing rule (`context/valuation-framework.md` → Cost of waiting).
2. Append a dated section under `## Post-mortem`: **every** checkpoint answered, or marked
   **unanswered** with where the answer will come from; did the thesis hold; the cost-of-waiting line;
   the lesson; the next review date.
3. Apply the mechanical test from `AGENTS.md`: does the disposition move a number (a position, a trip
   level, a fair-value anchor)?
   - **No, and the verdict is uncontested**: write it, set `status: reviewed`, roll `review` to the next
     date, and report it in one line. A later logged decision that contradicts the review's premise
     closes it the same way, with a pointer to that entry.
   - **Yes, or contested**: draft the post-mortem and the proposed change, and confirm with the person
     before saving.
4. Set `status: closed` only when the position is exited or the decision is fully resolved.

Run `longview validate` after each close.
