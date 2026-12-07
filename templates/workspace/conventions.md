# Conventions

File names, frontmatter schemas and the brief's layout. `longview validate` enforces the schemas and
the brief rules below; when this file and the CLI disagree, the CLI is what runs.

## File names

- Research note: `research/YYYY-MM-DD-slug.md` (for example `2026-01-15-AAA-valuation-anchor.md`).
  Fixed slugs: `SYMBOL-one-pager`, `SYMBOL-review` (a committee review), `discovery-screen`,
  `divergence-screen`.
- Journal entry: `journal/YYYY-MM-DD-SYMBOL-action.md` (for example `2026-01-15-AAA-pass.md`).
- Brief: `briefs/brief-YYYY-MM-DD.md`.
- Files starting with `_` are templates and are never validated as notes. Templates mark every blank
  with `{{...}}`; a note or brief that still contains one fails validation.
- Dates are ISO (`YYYY-MM-DD`) everywhere. Link notes with `[[wikilinks]]` by file name.

## Research notes

Research is read mostly by a future agent, so every note says whether it is live.

```yaml
---
type: valuation-anchor    # required: deep-dive | valuation-anchor | screen | earnings-preview | earnings |
                          #   comparison | sector | thematic | methodology | one-pager | pass | review
tickers: [AAA]            # required: a list; [] for a note about no single name
status: active            # required: active | superseded | archived
created: 2026-01-15       # required
updated: 2026-01-15       # optional; not before created
superseded_by: "[[2026-03-02-AAA-valuation-anchor]]"   # required when status is superseded; must exist
supersedes: "[[note]]"    # optional, on the newer note
related: ["[[note]]"]     # optional
note: "one line of nuance, e.g. which parts of a superseded note still stand"   # optional
---
```

1. Stamp `status: active` on creation.
2. Check `status` before citing a note. If it is superseded or archived, follow `superseded_by`.
3. When a note replaces another, the old one gets `status: superseded` and `superseded_by`; the new one
   gets `supersedes`. This is a content update: just make it.
4. Archive, never delete, when an event passes (an earnings preview after the print).
5. Superseded does not mean wrong. It means a newer note owns the live conclusion.

## Decision-journal entries

One file per actual decision, including deliberate holds and passes. Start from `journal/_template.md`.

```yaml
---
ticker: AAA               # required
action: pass              # required: buy | sell | add | trim | hold | pass
sleeve: main              # required: a sleeve key from longview.yaml, or a list of them
decided: 2026-01-15       # required
review: 2026-04-20        # required while status is open or reviewed: the next review date
status: open              # required: open | reviewed | closed
pass_type: own-only-cheaper   # required when action is pass: wont-own | own-only-cheaper
---
```

- `open`: review pending. `reviewed`: post-mortem written, still relevant, `review` holds the next date.
  `closed`: position exited or decision fully resolved; `review` may be empty.
- A review is due when its date arrives or its named trigger fires. Post-mortems are appended to the
  entry under `## Post-mortem`, one dated section per review; they answer every checkpoint the entry
  named and mark any unreachable one as unanswered.
- `journal/index.md` keeps the decision log, one row per entry. Review dates live only in frontmatter;
  `longview journal due` lists what is due, and `longview validate` warns on overdue reviews.
- The journal holds calendar checkpoints on decisions already made. Undone analysis belongs in
  `context/research-queue.md`.

## Citing evidence

Every data command appends what it fetched or derived to `state/evidence.jsonl`, one JSON object per line
with an `id` (`ev-` and 16 hex digits), `symbol`, `field`, `key` and `value`. `valuation` and `screen`
print the ids of the numbers they report; for the rest, find the line by symbol and field, for example
`grep '"symbol":"AAA"' state/evidence.jsonl | grep '"field":"roic"'` (keys and values are written without
spaces). A claim is **traceable** when it cites an id whose value matches it, or a link to a primary
source (a filing on sec.gov, the company's own release) that states it. Anything else is unverified.

## Review findings

A committee review (the `review` skill) runs three isolated passes: bull, bear and verifier. Each pass
returns one finding in this shape and nothing else; only findings reach the agent that writes the
synthesis.

```yaml
pass: bull                 # bull | bear | verifier
stance: supports           # supports | opposes | neutral, toward the proposal as worded
confidence: medium         # low | medium | high (below)
summary: >-                # 120 words at most, plain sentences, no number that is not in a claim
  ...
claims:                    # every decision-relevant factual claim, one per item
  - id: B1                 # pass letter (B bull, R bear, V verifier) and a number
    text: "TTM diluted EPS rose 12% over the year while the price fell 20%"
    evidence: [ev-0123456789abcdef]   # evidence-log ids or primary-source links; [] if none
risks:                     # what could go wrong for the proposal, most serious first
  - "..."
would_change: "the observable fact that would flip this stance"
# verifier only:
hard_limits:               # every limit, in this order, each with a result
  - limit: sizing-ceiling  # sizing-ceiling | concentration | logged-pass | no-add
    result: pass           # pass | breach | not-checked
    detail: "post-add weight from `longview tracker render`, against the bucket's ceiling"
    evidence: [...]
claim_checks:              # one per claim handed to the verifier
  - claim: C3
    result: supported      # supported | unsupported | contradicted
    note: "the cited id holds 0.118, not 0.12: rounds correctly"
```

- **Confidence.** `high`: the stance rests on traceable claims that agree with each other and no hard
  limit is in doubt. `medium`: the main claims are traceable but a material question is open. `low`: the
  stance leans on judgment, unverified numbers or a single source.
- **Hard limits win.** A `breach` is reported first in the synthesis and is never outweighed by the other
  passes, however confident. The limits: a **sizing ceiling** (the post-trade weight against the bucket's
  ceiling in `longview.yaml`, the normal ceiling at or below fair and the hard one at a fat-pitch tier);
  the portfolio's **concentration** level; a **logged pass** on the name whose reopen condition has not
  been met (a `wont-own` pass is never reopened by price); a sleeve listed in the name's **no-add** list
  in `context/levels.yaml`. `not-checked` says why (for example, no quotes for today).
- **Unsupported claims are dropped.** The synthesis keeps only `supported` claims, and lists every
  dropped one with the reason. A stance whose claims were all dropped is reported as unsupported.
- The synthesis is a research note of type `review`, one page above an appendix that holds the three
  findings verbatim.

## Briefs

A brief is two parts in one file: **the read** (what the person reads) above a horizontal rule, and
**the working record** (tables and one-liners, mostly CLI output) below it. Start from
`briefs/_template.md`. Put a blank line before the rule.

```yaml
---
type: brief               # required
date: 2026-01-15          # required: the run date, which picks that day's tracker output
day: quiet                # required: quiet | signal (a trip, a worked queue item, a review close, a bench crossing)
---
```

**Budgets** (set in `longview.yaml` under `brief:`): the read is at most `read_words_quiet` words on a
quiet day and `read_words_signal` on a signal day; the whole file is at most `total_words`. A word is a
whitespace-separated token containing a letter or digit, outside the frontmatter and HTML comments. When
over budget, cut prose first, never the calls list or the tables; move analysis to a research note and
link it.

**Silence rules.**
- Silence is compliance. A rule that did not fire produces no text. The only required negatives are the
  filings line and the tracker's alerts-log line.
- Unchanged means unmentioned. A quiet name appears only in its table row.
- Tables carry state; prose carries change.
- Research is worked in a research note; the brief carries at most 5 lines and a link.
- One line means one line: housekeeping, bench and ledger lines are 25 words or fewer.

**The number check.** Every data number in the read must be found in `state/evidence.jsonl` or in that
day's tracker output (`state/tracker/tracker-DATE.json` or `.md`) within the rounding its display implies
(`$95` covers 94.5 to 95.5; `5.2%` covers 5.15 to 5.25; a stored fraction 0.052 also counts as 5.2%).
Signs are ignored. Not data, so never checked: dates, times, years, list numbering, queue ids (`#3`),
link targets, filing form names (10-K), index names (S&P 500), labels touching letters (Q3, FY26, 52-week,
3rd), and bare whole numbers below 10 or followed by a count word (3 calls, 5 trading days, trip 2/3).
Everything with a currency sign, %, decimal point, thousands comma, magnitude (k, M, B), multiple sign
(x) or unit (pts, bps) is data, and so is any other bare number of 10 or more. Extra names whose digits
are not data go in `brief.ignore_terms` in `longview.yaml`.
