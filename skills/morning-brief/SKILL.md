---
name: morning-brief
description: Write the daily morning brief in a longview investing workspace (a folder with longview.yaml) - run `longview daily`, read what changed, write the short read (today's calls first, then only what moved), do the bookkeeping the workspace allows, and pass `longview validate --brief`. Use this whenever the person asks for today's brief, the morning brief, a daily read on their watchlist or holdings, "what happened overnight", or when a scheduled daily run fires in such a workspace.
---

# Morning brief

The person reads the top of the brief and skims the rest. Your job is the read: the decisions they
need to make today and what moved, in a few minutes of reading. `longview daily` has already fetched
the data, done the arithmetic and rendered the working record; you add judgment, not numbers.

The rules live in the workspace: `AGENTS.md` (confirm-first, the carve-outs, which command owns which
number) and `conventions.md` (brief layout, budgets, silence rules, the number check).
Paths below are the defaults. A workspace can name its folders and files differently under `paths:` in
`longview.yaml`; use the path `longview daily` prints for the brief, and the workspace's own names for
the rest.

## 1. Run the day

```
longview daily
```

It prints one line per stage and the brief's path. If it prints only that there is no new session
(a market holiday, or the closes are not in yet), there is no brief today: say so in one line and stop.
On exit 1 the failed stage is named. Re-run once if the cause looks transient (a network error). If it
still fails:

- quotes, tracker, snapshot or brief failed: there is no brief. Write nothing, report the stage and
  its message, and stop.
- another stage failed: the brief exists and is marked incomplete. Write the read, say in one line
  what is missing, and report that validation fails on it until a re-run succeeds.

## 2. Read what changed, then only what it points to

Open `briefs/brief-DATE.md`. The generated block on top (charts, what changed, the Market line) and
the working record (tracker tables, filings, reviews due, workspace checks) are the day's facts.
Then load only what they make relevant:

- a TRIPPED name: its section in `context/watch-config.md` (the on-trip checklist) and its live
  research note;
- a near or moved name: its watchlist entry, if you need the thesis to say why the move matters;
- a listed filing: the filing itself, before writing about it;
- a review due: its journal entry;
- `context/research-queue.md`, and the read of the previous brief (to know what was a call).

A quiet name gets nothing.

## 3. Write the read

Replace the two `{{READ PENDING}}` placeholders. Write outside the generated markers: a re-run of
`daily` rewrites what is inside them and keeps the rest.

**Your calls today** comes first. A numbered list, one decision per item in three lines or fewer:
the decision, the tracker number that drives it, what expires or reopens it, a link to the case.
Calls come only from a tier tripped at `trip 1/3` or `2/3`, an item awaiting the person's wording
under confirm-first, a bench name crossing its level, or a worked queue item whose result needs a
decision. If there are none, the single line **No calls today.**

**What moved**: whether the backdrop changed or persisted, in one or two sentences. The Market line
and the charts sit directly above the read, so interpret them and do not repeat their figures. Then only the names the tracker flags tripped, near or moved: why, and the read (more
interesting on price, or the thesis is being challenged). Work the on-trip checklist for a tripped
name here. Close with the tracker's Quiet line.

The "why" comes from a filing or the news. Say it in words with the link; a figure from an article
(a revenue number, a charge, a guidance range) has no source in the workspace and fails the number
check, so it goes in the research note with its link, not in the read. If you could not check the
news, say so in one line rather than guessing a cause.

These keep the brief short and true:

- Unchanged means unmentioned. Do not restate a thesis or a read an earlier brief carried; link it.
- A rule that did not fire gets no text.
- Copy every number from the brief's blocks or a command's output. Never compute, re-round or
  estimate one, and leave out market figures the Market line does not carry.
- Budgets and the rest of the layout: `conventions.md` → Briefs. Set `day: signal` when you work an
  item, close a review or report a bench crossing.

## 4. Bookkeeping: make the carve-outs, propose the rest

Make without asking what `AGENTS.md` lists as carve-outs: close a falsified or uncontested review,
delete a number restated outside its home, work a queue item that reaches age 3 (or the brief its
window names), log the pass and reset the clock for a tier at `trip 3/3`, reconcile holdings to a
broker file, keep the bench roster. Age each open
research-queue item by one, once per session (a re-run of the same brief does not age it again). Each
change gets one line after the record block (Housekeeping: what changed, under which rule), plus the
Research queue line.

Anything structural (a position, a watchlist name, a level, a fair value, a new journal entry) you
propose as a call with drafted wording. You do not make it.

## 5. Research goes in a note

Work anything longer than a few lines (a queue item, a post-mortem, an anchor check) in
`research/DATE-slug.md` with the frontmatter in `conventions.md`. The brief carries at most five
lines: the conclusion, the two or three numbers that drive it, and the link.

## 6. Validate and finish

```
longview validate --brief briefs/brief-DATE.md
```

Fix every problem and run it again until it is clean. An unsourced number: find the command that
produces it, or cut it. Over budget: cut prose, never the calls or the tables. Run
`longview validate` as well if you edited a file of record. Then tell the person, in a few lines,
the calls (or that there are none), what you fixed, and anything that failed.

## Unattended runs

A scheduled run has no one to ask. Make the reasonable choice, state it in the brief, and carry on.
When the scheduler has already run `longview daily` for today (the prompt says so, or `longview status`
shows today's daily as ok and the brief exists), skip step 1 and start from the brief.
Never ask and never invent a value: a failed fetch is reported as a failure. Never set `model_free`;
that flag is for days the person runs `longview daily --model-free` with no agent at all.

The run has a fixed permission list, because nobody is watching it and it reads the web. It can write
the brief, research notes, journal entries, `context/research-queue.md` and
`context/known-data-gaps.md`, run `longview tracker reset-clock`, search the web and read sec.gov
pages. Everything else is denied: the watchlist, the bench, holdings, levels and a reopen price among
them. When a carve-out calls for one of those, do not retry or work around the denial. Write one
Housekeeping line saying what is owed and under which rule, and the next session with the person makes
it. A tier at `trip 3/3` still gets its journal pass and its clock reset; the reopen price goes in the
brief as a call. Run `longview` commands as written, without redirecting their output.
