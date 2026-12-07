---
name: setup
description: Interviews a new longview user and fills their workspace after `longview init` - accounts and owners (sleeves and portfolios), holdings typed or pasted from a broker export, core versus active positions, the SEC contact, the investing method, a first watchlist with fair values and trip levels agreed one by one, and scheduling. Use it when someone has just run `longview init`, says "set me up", "get started", "import my holdings", "onboard me", or when `longview validate` or the tracker shows an empty workspace. Asks one question at a time and works for someone who has never edited YAML.
---

# Setup

The person may never have edited a config file. You do all the editing; they answer plain questions.
Ask **one question at a time**, wait for the answer, and show what you are about to write as a short
table or sentence (not YAML) before writing it. Nothing structural is written until they confirm it. If
they stop partway, everything confirmed so far is saved in the files, so the next session can resume.

Never copy account numbers, logins or a broker export file into the workspace. Use plain labels
("Brokerage", "Retirement", "Parent's account").

## 0. Start

Check that the current folder holds `longview.yaml`. If not, offer to run `longview init FOLDER`. Read
`longview.yaml`, `holdings.yaml` and `context/levels.yaml` to see what is already filled. Then tell the
person in three sentences what will happen: a few questions about their accounts and holdings, a choice
about method, a first watchlist, and a test run, with nothing saved without their yes.

## 1. Accounts, owners and sleeves

Ask which investment accounts they want covered. For each, ask whose money it is.

Explain once: a **sleeve** is a pool of money sized on its own (usually one account); a **portfolio**
is one owner's money. Sleeves with different owners are never mixed in one list or one decision.

Propose the `sleeves:` block of `longview.yaml`: a short key and a label per sleeve, its `portfolio`, and
its cash-equivalent symbols (ask what their cash sits in, such as a money-market fund symbol). Replace
the placeholder `main` sleeve. Keep the `portfolios:` keys equal to the portfolio names you used, or
the config will not load. Skip `add_size`, `cash_floor` and `name_cap` unless they say they add in fixed
amounts; then ask for the amount.

## 2. Holdings

Ask them to type their positions or paste an export from their broker (CSV or copied text). Parse it into
`holdings.yaml` under the right sleeve: `symbol`, `shares`, `cost_basis` (per share; if the export gives a
total cost, divide by shares and say so). Cash and money-market lines become the sleeve's cash-equivalent
symbol with shares equal to dollars. Show the parsed result as a table, list any row you could not parse
(options, bonds, unknown symbols) and ask how to treat it. Never guess a share count.

## 3. Core or active

Explain in one or two sentences: **core** positions are index ballast, held for the market's return with
no fair value, trip levels or size limits; **active** positions are the single names you size by
conviction, and each gets a quality bucket and ceilings. Mark index funds and broad ETFs `role: core` by
default and tell them you did; ask about anything unclear (a sector fund, a single-country fund).

Every active holding needs an entry in `context/levels.yaml`. Ask its bucket with the framework's two
questions (is the fair value estimate reliable? does the business compound while you wait?), and add it
as `type: ADD`, `status: pending` until step 6 gives it levels, with a `### SYM — Name` section under
`## Pending` in `context/watch-config.md`. The commented example in `context/levels.yaml` shows the shape.

## 4. The SEC contact

Explain: the SEC asks every automated program that downloads its filings to identify itself with a name
and email, so it can reach someone if a program misbehaves. longview sends it only to sec.gov, with
filing requests; it stays in their own `longview.yaml` (or the `LONGVIEW_SEC_CONTACT` environment
variable, if they prefer it outside the file). Ask for it and write it as `sec_contact: "Name email"` under `data:` (the commented line is already there). If they decline,
say what stops working: fundamentals, filings checks, past P/E and the divergence screen.

## 5. The method

Summarize `context/philosophy.md` in five short bullets and the sizing defaults from `longview.yaml`
(Compounder ceilings 20% normal and 25% hard, Value 8% and 10%, of a sleeve's active positions plus cash;
a flag when one active position reaches 10% of a portfolio). Ask: keep the default method, or change
something? If they change it, edit `context/philosophy.md` or `context/valuation-framework.md` with them,
and keep the framework's sizing table and the `buckets:` ceilings in `longview.yaml` equal.

## 6. A first watchlist

Ask which names they want watched: their active holdings, and any they want to own at the right price.
Take them one at a time:

1. Run `longview edgar fundamentals SYM` and `longview valuation history SYM`.
2. Propose a bucket, a fair value and tiers, with the reasoning in a few lines and every number from that
   output: for a Compounder, a starter tier at fair and a fat-pitch tier about 10% below (not below prior
   crisis lows); for Value, a deep discount to mid-cycle value. Say plainly that a first fair value is
   rough and that the `single-name` skill makes a decision-grade one.
3. Ask them to confirm, change or skip **each** number. A skipped name stays `pending`.
4. On a yes, write the `context/levels.yaml` entry (`status: active`, `fair`, `fair_label`, `tiers`; `type`
   ADD if held, ENTRY if not), its `### SYM — Name` section under `## Active` in `context/watch-config.md`
   saying ACTIVE and stating each tier and the fair label in dollars, and its `context/watchlist.md` entry
   (View, What would make me wrong, Monitor) drafted for them to confirm. Then run `longview tracker check`.

If EDGAR is unavailable, offer to leave every name `pending` and come back once the contact is set. Do not
propose a fair value from memory.

## 7. Scheduling

Two jobs need no model and run from the machine's own scheduler (launchd on a Mac, systemd or cron on
Linux): `longview daily` on weekday mornings and `longview watch` after the close. Ask what time they
want the morning run, then run `longview schedule install --morning HH:MM` and show what it prints. It
only prints the files; the person adds `--write` and runs the load command themselves. Never load,
start or edit a schedule for them. If they use Claude Code and want the brief written unattended,
`--agent claude` adds a headless morning-brief run after the daily; `longview schedule permissions`
shows the narrow permission rules it runs under. The scheduler needs a stable `longview` (installed
with `uv tool install`, as in the README); if `schedule install` says so, point them there.

On a harness with its own scheduled tasks (Cowork, the Claude desktop app), a scheduled task can run the
morning-brief skill instead. The weekly screens are run on request or as a scheduled task of the
harness. Do not invent steps for a harness.

## 8. Check and show

Run `longview validate` and fix every problem it reports (it names the file and the rule). Then run
`longview daily --no-commit` and show the result: what the tracker sees, any trip, any failed fetch. End
with a short list of what was set up, what was skipped, and what to do next.
