---
name: review
description: The investment committee for a longview workspace - three isolated passes (bull, bear, verifier) on a new pick or a pending decision, then a one-page synthesis. Use it when the person asks to "review", "pressure-test", "red-team", "stress-test" or "get a second opinion on" a buy, add, trim, sell or pass, when a new name is about to be promoted or bought, or before logging a decision that moves money. Hard limits (sizing ceilings, concentration, a logged pass not yet reopened) lead the synthesis and are never outvoted. It never issues a buy or sell instruction.
---

# Review

A single analyst talks themselves into things. The committee keeps three views apart so each is argued on
the evidence, then lets the record and the limits, not the loudest pass, set the frame. The person
decides; the synthesis lays out where the cases disagree and what would settle it.

The finding schema, the hard limits and the drop rule live in `conventions.md` → Review findings and
Citing evidence. Read that section before starting; this skill does not restate it.

## 1. Frame the question

Write the proposal as one line the passes can test, with the sleeve and size if known: "Add 40 shares of
AAA in the main sleeve at about the starter tier." If the size is unknown, use the tranche the person
named or the bucket's normal ceiling, and say which.

Then collect the **file pointers** every pass gets (paths only, no summary of what they say):
`context/philosophy.md`, `context/valuation-framework.md`, the name's watchlist entry and row in
`context/levels.yaml`, its live research notes, any journal entries for it, `holdings.yaml`,
`longview.yaml`, `conventions.md`.

Refresh the shared numbers once so all passes cite the same evidence ids and files (SCRATCH is a
scratch folder outside the workspace):

```
longview quotes fetch                                  # today's closes for the workspace's names
longview tracker render --quotes state/quotes/quotes-DATE.json --json SCRATCH/tracker-now.json   # no --commit
longview valuation history SYM
longview screen divergence SYM --years 1
longview edgar filings SYM --days 120
```

If `edgar`, `valuation` or `screen` stops with `SEC EDGAR needs a contact`, ask the person for a name
and email (the SEC asks every program that downloads its filings for one; longview sends it only to
sec.gov), write it as `sec_contact: "Name email"` under `data:` in `longview.yaml`, and re-run. With no
one to ask, or if they decline, carry on without them: tell every pass so, and claims that need those
numbers get cited to filings by link or come back unsupported. Record the failure in the synthesis.
A premise in the request (such as "it fell 4% today") is a claim like any other: check it, for example
with `longview quotes fetch SYM`, which prints the last close, the previous close and the day's change
for any symbol and records them as evidence.

## 2. Run the passes in isolation

Each pass gets **only** the question, the file pointers, the commands above (it may run more `longview`
commands and read primary filings), its brief below, and the finding schema. It never sees another pass's
reasoning, stance or confidence.

- **With subagents** (for example Claude Code's Agent tool, or any harness that starts a worker with a
  fresh context): start the bull and bear passes at the same time, each with its brief as the whole
  prompt. When both return, start the verifier.
- **Without subagents**: run the passes one after another. Before each, re-read its brief and the files
  as if new; do not reread or quote an earlier pass's reasoning; write each finding to a scratch file and
  keep only that. Say in the synthesis that the passes shared one context, which is weaker isolation.

**Bull brief.** Make the strongest honest case for the proposal as worded: the business and moat, why
the price is acceptable for its bucket, why now. Every factual claim cites an evidence id, a saved tracker
output or a primary link; leave out what you cannot source. If no honest case exists for the proposal as
worded, return `neutral` or `opposes` and say why: that is a valid finding, not a failed pass. Return one
finding.

**Bear brief.** Make the strongest honest case against the proposal: value-trap signs, a weakening moat,
the earnings line, valuation against the bucket's required margin of safety, what is already priced in,
better uses of the money. Same evidence rule. Return one finding.

**Verifier brief.** You are not arguing a side. (1) Test every hard limit in `conventions.md`, in order.
*Sizing ceiling and concentration*: let the tracker do the what-if. Copy `holdings.yaml`
to SCRATCH, add the proposed shares and take their cost (shares × the close in the evidence log) out of
the cash line that pays for it, then run `longview tracker render --positions SCRATCH/holdings.yaml
--quotes ... --json SCRATCH/tracker-after.json` (no `--commit`; add `--quote SYM=PRICE` to test the add
at a tier price). Read the post-trade weight, the ceiling flag and the share of the portfolio from that
output. The tracker sizes only names in `context/levels.yaml`; for a new name, add a temporary entry with
the bucket its research note proposes to a copy of the workspace, or report `not-checked`. *Logged pass*:
journal entries for the name with `action: pass`, plus `resolved_by` and `reopen_below` in
`context/levels.yaml`; take each leg of the reopen condition and say whether it is met, unmet, or needs
judgment. *No-add*: is the sleeve in the name's `no_add` list? The rule for each result is in
`conventions.md`. (2) For each claim in the list you are given, look up its evidence: does the id
exist in `state/evidence.jsonl` and does its value match the claim at the claim's rounding, or does the
link state it? Mark it supported, unsupported or contradicted. Return one finding with `hard_limits` and
`claim_checks` filled.

The verifier's claim list is built by you from the bull and bear findings: each claim's text and
evidence only, renumbered C1, C2, ... in mixed order, with no stance, summary or pass label. Keep the
mapping back to B and R ids to yourself.

## 3. Write the synthesis

Drop every claim the verifier marked unsupported or contradicted, then write
`research/YYYY-MM-DD-SYM-review.md` (`type: review`, `tickers: [SYM]`, `status: active`). One page,
about 600 words above the appendix, in this order:

1. **Question**, as framed, with the date and the price used.
2. **Hard limits**, every one with its result. A breach is stated first and plainly ("This add would take
   AAA past the 25% hard ceiling"); nothing below can outweigh it. If a limit was not checked, say why.
3. **Where the cases agree.**
4. **Where they disagree, and what evidence would settle each point**: a specific print, filing, number
   or date, not "more research".
5. **Stances**: each pass's stance and confidence, one line each, and what would change each view.
6. **Dropped claims**: every one, with the verifier's reason. If a pass lost all its claims, say its stance
   is unsupported.
7. **Process notes**: how the passes ran (subagents or sequential), any command that failed.

Appendix: the three findings verbatim as YAML blocks.

Never write "buy", "sell" or a recommendation in your own voice (the appendix holds the passes' own
words); the decision is the person's. If they
then decide, the `log-decision` skill drafts the journal entry. Run `longview validate` and reply with
the hard-limit results, the main disagreement and what would settle it, and the note's path.
