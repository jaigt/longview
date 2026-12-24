# Sample workspace

`sample-workspace/` is what longview leaves behind after a first day, for an invented portfolio: a
taxable account and a Roth IRA, about $79,000. Nothing in it is advice or anyone's real holdings.

It was produced on 2026-12-24 by running, in an empty folder, `/longview:setup`,
`/longview:morning-brief`, `/longview:single-name BRK.B`, then telling the agent to log a decision on
MSFT. Start with these:

- [the brief](sample-workspace/briefs/brief-2026-12-24.md): the charts and the agent's read on top, the
  tracker's tables below
- [the Berkshire research note](sample-workspace/research/2026-12-24-BRK.B-deep-dive.md)
- [the journal entry](sample-workspace/journal/2026-12-24-MSFT-hold.md) for the add that was declined
- [`levels.yaml`](sample-workspace/context/levels.yaml) and
  [`holdings.yaml`](sample-workspace/holdings.yaml), the two files the tracker reads

Notes link to each other with `[[wikilinks]]`, which Obsidian follows and GitHub shows as plain text.

Left out to keep the repository small: the SEC and price cache, the logs, and all of the evidence log
except the entries these files cite or the brief's numbers are checked against. The SEC contact line in
`longview.yaml` is back to its placeholder, so set your own before running `longview daily` here.
