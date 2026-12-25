---
name: discovery-screen
description: The weekly outward-looking idea screen for a longview workspace - quality first and price-blind. Use it when the person asks for new ideas, "anything worth adding to the bench?", "find me great businesses", "run the weekly discovery screen", or when a scheduled weekly discovery run fires. Works the bench's candidate queue, then one rotating source lane, writes a one-pager for at most three candidates with the level at which each "gets interesting", adds them to the bench, and logs what was discarded and why. Never a buy call.
---

# Discovery screen

Discovery starts from quality and waits for price, never the reverse. A great business is the input; price
is a later question. Screening on what is moving, on volume or on momentum selects for the opposite of
mispriced quality, so do not do it. Zero candidates is a valid result: never manufacture one.

## 1. Read first

If the folder has no `longview.yaml`, offer to run the `setup` skill now; an unattended run says so in
one line and stops.

- `context/bench.md`: the roster, the candidate queue (your first stop) and the factor exposure section.
- `context/watchlist.md` and `holdings.yaml`: what is already owned or watched, so a candidate's overlap
  with a concentrated factor can be stated.
- `context/valuation-framework.md`: buckets, and how the required margin of safety differs between them.
- The last few `research/*-discovery-screen.md` notes: which lane ran last, and what was discarded and why.
- Passes: `grep -l "action: pass" journal/*.md` and research notes of `type: pass`. A name passed as
  `wont-own` is not re-pitched; any other passed or discarded name only with a material new fact.

## 2. The screen

**Queue first.** Work each unworked name in the bench's candidate queue: quality test, then a one-pager
or a discard with a one-line reason.

**Then one source lane**, rotating from the one the last screen ran (say which lane ran and why):

1. **Economics**: sustained high ROIC, strong free-cash-flow margins, sane leverage, a reinvestment
   runway. Use `longview edgar fundamentals SYM` across a sector, and rotate sectors week to week.
2. **Divergence, outward**: `longview screen divergence SYM ...` over quality names *outside* the
   watchlist and bench (the weekly divergence screen covers inside). Apply the two-part test: a real gap
   and durable earnings power.
3. **Quality-filtered drawdowns**: names well below their highs. Price picks the pond only; discard
   anything without a moat case within a few minutes.
4. **Adjacency**: competitors, suppliers and customers of names already owned.
5. **Holdings filings of quality-focused investors** (13F, in the weeks after each quarter's deadline):
   what they added.

The quality test comes before any valuation: would you want to own this business at some price? Look for
a nameable moat with evidence (ROIC and margins through a cycle, pricing power, share stability), honest
capital allocation and a runway.

## 3. Output

**At most three candidates, usually zero or one.** For each, write
`research/YYYY-MM-DD-SYM-one-pager.md` (`type: one-pager`, `status: active`, frontmatter per
`conventions.md`), business and moat first:

1. What the business does and why it wins: the moat, pricing power, returns on capital. This is the bulk
   of the page.
2. Its bucket, per the framework's two questions.
3. A **rough** fair value with the math shown and every input cited (an evidence id from the CLI or a
   filing link), labeled rough, not decision-grade.
4. The level at which it **gets interesting**, derived by bucket: at or near rough fair for a
   Compounder, a genuine discount to mid-cycle value for Value. It is a "start real work" tripwire,
   not a buy level.
5. Factor overlap with what is already owned, stated plainly (information, not a veto).
6. The disconfirming case: what would make it a value trap or a quality failure.

Then write the screen log `research/YYYY-MM-DD-discovery-screen.md` (`type: screen`, `tickers: []`):
which lane ran and the universe covered; every name looked at and discarded with a one-line reason, so
later runs don't re-tread it; the candidates, linked; and the bench changes below.

If there is no SEC contact and the person is here, ask for a name and email (the SEC asks every program
that downloads its filings for one; longview sends it only to sec.gov), write it as
`sec_contact: "Name email"` under `data:` in `longview.yaml`, and carry on. An unattended run has no one
to ask. If a source still fails (no contact, a fetch error), say so in the log, keep the quality test on
what you could verify, and label unverified numbers; do not fill them from memory.

## 4. Bench changes

- **Add each candidate to the roster** in `context/bench.md` under the bench carve-out in `AGENTS.md`:
  bucket, gets-interesting level, a one-line reason and the one-pager link. The carve-out allows three
  bench changes a week; past that, leave the rest in the candidate queue for next week.
- Small updates you just make, each with one changelog line in `bench.md`: adding a surfaced name to the
  candidate queue with its one-pager link; removing a queue name that failed the quality test, with a
  pointer to the screen log.
- Promoting a bench name to the watchlist is confirm-first: propose it. Never arm a trip level, set a
  fair value or log a decision from this screen.

Run `longview validate`. Reply with the lane, the candidates (or "none this week" and why), and the bench
changes made.
