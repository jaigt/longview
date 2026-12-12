# Known data gaps

Standing data limitations and reading traps, logged once so a brief can say "known gaps unchanged"
instead of re-explaining them. A caveat earns a full write-up in a brief only when it is new, has
materially changed, or is resolved (then move it to Resolved with the date).

The rows below are traps that apply to anyone using free market data. Add your own as you hit them.

## Active gaps

| Gap | What it affects | How to handle it |
|---|---|---|
| An after-close quote can be an extended-hours print, not the official close | Any trip that fires on the close and bounces after hours | Take closes from the daily bar (`longview quotes fetch`), never a live "last" field read after the close. |
| A 52-week range from a thin over-the-counter line can be just today's range | Any argument about where a level sits in the 52-week range | If the 52-week low equals the session low exactly, treat the field as unpopulated. Take the range from the home listing or the workspace's own record. |
| A feed's "forward EPS" is usually next fiscal year, not the next twelve months | Every forward multiple | Check it against management's own growth guide applied to the last reported year. Label a next-fiscal-year figure as FY(n+1), not "forward". |
| A past trailing multiple must use the EPS known at that date | Any "the market used to pay X times" claim | Use `longview valuation pe-at`, which pairs each price with the trailing EPS known then. Compare trailing with trailing, forward with forward. |
| GAAP EPS is distorted when a company marks large equity stakes through earnings | Trailing P/E and its percentile for any company with big minority stakes | Before quoting one, check whether net income is far above operating income, forward EPS is below trailing, a huge EPS "surprise", or cash flow diverging from earnings. Rebuild on operating earnings. |
| A depositary receipt can trade at a premium or discount to the home listing | Any valuation of a dual-listed company | State both: the home line (the business) and the receipt (what you pay). Derive the premium from market caps; never derive the home price from the receipt. State the ratio of shares per receipt. |
| Screener valuation cards can mix periods | Any multiple taken from a card | Back-solve the implied margins from the card before quoting it. If they are impossible, at least one denominator is stale. |
| Foreign filers have no XBRL fundamentals in EDGAR | Fundamentals for non-US filers | Build from home-market disclosures, label medium confidence, and do the math in local currency on both sides. |
| EDGAR's structured API omits figures reported per share class or tracking stock | EPS and share counts for multi-class filers (Visa, Berkshire, tracking stocks) | `longview` reads the symbol's own class from each filing's XBRL and says so in a note; that reaches back to 2019 only. Where the note says no per-class EPS was found, read EPS from the 10-K/10-Q. |
| A reorganized company gets a new SEC registrant number and its history stays under the old one | Fundamentals and P/E history after a holding-company reorganization | The command names the successor filing. Find the predecessor's CIK in EDGAR's company search and set `data.predecessor_cik` in longview.yaml. |
| EDGAR structured data starts around 2009 | Multi-cycle work needing earlier years | Read older annual reports by hand; do not claim the structured history covers earlier cycles. |
| Book ROIC is distorted by buybacks, goodwill or REIT structure | ROIC from book equity for those companies | Treat it as not meaningful; use an invested-capital build instead. |
| Consensus targets go stale after a structural change (spin-off, merger) | Price targets mid-restructuring | Ignore consensus until the sell side re-bases; anchor to your own re-based valuation and say so. |
| Same-day earnings-call transcripts are usually not available | Post-earnings reviews with a call-only question | Read the quarterly report filed the same day before concluding a question is unanswerable. Check for the transcript the next morning, not the same afternoon. |
| Some companies hold no earnings call at all | Management-candor reads | If no transcript exists for any past quarter, stop looking; use the written shareholder letter and filed Q&A instead. |
| Sector and regime data lags about a day | Market-context reads | Stamp them "as of the prior close"; backdrop, not an intraday signal. |
| Day P&L reads zero on market holidays | The day P&L column | Note it as a holiday artifact; open P&L is still valid. |

## Resolved

| Gap | What it affected | Resolution |
|---|---|---|

## Changelog

One line per gap added, changed or resolved, 25 words or fewer.
