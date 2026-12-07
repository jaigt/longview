---
ticker: "{{SYMBOL}}"
action: "{{buy | sell | add | trim | hold | pass}}"
sleeve: "{{sleeve key from longview.yaml}}"
decided: "{{YYYY-MM-DD}}"
review: "{{YYYY-MM-DD}}"
status: open
pass_type: "{{wont-own | own-only-cheaper — passes only; delete this line otherwise}}"
---

# {{YYYY-MM-DD}} — {{SYMBOL}} — {{Action}}

## Size

{{Amount and shares, and the weight from `longview tracker render` against the bucket ceiling. For a pass:
the size that would have been deployed.}}

## Thesis — why

{{Two to four sentences in the person's own words. Link the research note for the full case.}}

## What would make me wrong

- {{Specific, observable thesis-breakers.}}

## Valuation at decision

- {{Price, key multiples, the fair-value anchor and the margin of safety or its absence, each from CLI
  output or a linked note.}}
- **Bucket:** {{Compounder or Value — see context/valuation-framework.md}}
- **Pass type (passes only):** {{won't own (a lower price does not reopen it) or own only cheaper (convert
  to a scale-in-at-fair plan)}}
- **Reopens on (passes only):** {{the price or condition that reopens it}}

## Cost of waiting (Compounder pass or hold-no-add only)

{{Forgone total return against the broad index since the decision, updated at each review, split at any
change of the governing rule.}}

## Review

- **Review date and trigger:** {{YYYY-MM-DD — earnings, an event, or a set interval}}
- **Checkpoints:** {{the two or three facts that settle whether the thesis held}}

## Post-mortem

<!-- Empty until the first review. Then one dated section per review: every checkpoint answered (or
marked unanswered, with where to get it), did the thesis hold, the lesson, the next review date. -->
