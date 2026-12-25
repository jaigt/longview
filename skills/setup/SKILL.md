---
name: setup
description: Interviews a new longview user and fills their workspace - runs `longview init` if the folder is empty, then accounts and owners (sleeves and portfolios), holdings read from a connected broker tool, typed, or pasted from an export, core versus active positions, the SEC contact, the investing method, a first watchlist with fair values and trip levels confirmed in one table, and scheduling. Use it when someone says "set me up", "get started", "import my holdings", "onboard me", has just run `longview init`, or when `longview validate` or the tracker shows an empty workspace. Asks only what the person alone can answer and works for someone who has never edited YAML.
---

# Setup

The person may never have edited a config file. You do all the editing; they answer plain questions.

**Ask only for what the person alone knows.** That is five things: which accounts and whose money, the
SEC contact, which names to watch, the fair values and trip levels (one confirmation for the whole
table), and the schedule. Ask them one at a time. Everything else you decide from the rules below, write,
and then show as a short table or sentence (not YAML) with what to say to change it. A question the
person can only answer "yes" to is not a question: do not ask permission to write a default, to save
what they just told you, or to run a read-only command.

If they answer "up to you" or "you decide", take the default, say which one you took, and do not ask
again for the rest of that step. If they stop partway, everything written so far is in the files, so
the next session can resume.

Never copy account numbers, logins or a broker export file into the workspace. Use plain labels
("Brokerage", "Retirement", "Parent's account").

## 0. Start

If the current folder has no `longview.yaml`: when the folder is empty, run `longview init` in it and say
so; when it holds other files, ask before creating a workspace among them. Read `longview.yaml`,
`holdings.yaml` and `context/levels.yaml` to see what is already filled, and skip the steps that are.
Then say in two sentences what will happen: a few questions about accounts and names to watch, then a
test run and the first brief.

## 1. Accounts, owners and sleeves

If a connected tool can list their accounts and positions (a broker's MCP server, for example), offer to
read from it; otherwise ask which investment accounts they want covered. Either way, ask whose money
each account is unless that is already plain.

A **sleeve** is a pool of money sized on its own (usually one account); a **portfolio** is one owner's
money. Sleeves with different owners are never mixed in one list or one decision. Say this once, in the
same message that shows what you wrote.

Write the `sleeves:` block of `longview.yaml`: a short key and a label per sleeve, its `portfolio`, and
its cash-equivalent symbols (money-market funds and Treasury-bill funds they hold as cash; ask only when
a holding could be either cash or a bond position). Replace the placeholder `main` sleeve. Keep the
`portfolios:` keys equal to the portfolio names you used, or the config will not load. Skip `add_size`,
`cash_floor` and `name_cap` unless they say they add in fixed amounts; then ask for the amount.

## 2. Holdings

Take positions from the broker tool, or ask them to type them or paste an export (CSV or copied text).
Write them to `holdings.yaml` under the right sleeve: `symbol`, `shares`, `cost_basis` (per share; if the
source gives a total cost, divide by shares and say so). Enter every position, cash equivalents
included, with its real share count; the tracker prices them. Uninvested cash with no symbol is left
out unless it is material; say how much you left out.

Show the result as one table per sleeve. Stop and ask only about a row you could not parse (options,
bonds, unknown symbols). Never guess a share count.

## 3. Core or active

**Core** positions are index ballast, held for the market's return with no fair value, trip levels or
size limits. **Active** positions are the single names sized by conviction; each gets a quality bucket
and ceilings.

Mark broad index funds, and diversified factor or region funds, `role: core`. Single stocks are active.
Give each active holding a bucket from the framework's two questions in
`context/valuation-framework.md` (is the fair value estimate reliable? does the business compound while
you wait?) and add it as pending:

```
longview tracker set SYM --pending --name "Company" --bucket Compounder --type ADD --sleeves KEY --reason "levels come in the watchlist step"
```

Show one table (symbol, core or active, bucket, one-line reason) and say which rows you were least sure
of. Ask only about a holding that is neither a fund nor a single business, such as a sector or
single-country fund.

## 4. The SEC contact

Explain: the SEC asks every automated program that downloads its filings to identify itself with a name
and email, so it can reach someone if a program misbehaves. longview sends it only to sec.gov, with
filing requests. Ask for it and write it as `sec_contact: "Name email"` under `data:` in `longview.yaml`
(the commented line is already there). Mention the `LONGVIEW_SEC_CONTACT` environment variable only if
they hesitate to put an email in the file. If they decline, say what stops working: fundamentals,
filings checks, past P/E and the divergence screen.

## 5. The method

Keep the preset the workspace was created with. Summarize `context/philosophy.md` in five short bullets
and the sizing defaults from `longview.yaml` (Compounder ceilings 20% normal and 25% hard, Value 8% and
10%, of a sleeve's active positions plus cash; a flag when one active position reaches 10% of a
portfolio), point out any holding that already breaks a ceiling, and say that the method can be changed
at any time by asking. Then go on to the watchlist without waiting. If they do ask for a change, edit
`context/philosophy.md` or `context/valuation-framework.md` with them, and keep the framework's sizing
table and the `buckets:` ceilings in `longview.yaml` equal.

## 6. A first watchlist

Ask which names they want watched: their active holdings, and any they want to own at the right price.

For every name, run `longview edgar fundamentals SYM` and `longview valuation history SYM`. Then put
all the proposals in **one table**: name, held or watching, bucket, last close, fair value, each tier,
and the basis in a few words, with every number taken from that output. For a Compounder, a starter
tier at fair and a fat-pitch tier about 10% below (not below prior crisis lows); for Value, a deep
discount to mid-cycle value. Below the table, list the names you could not value and the reason for
each (no EPS in EDGAR, a foreign filer, losses), and flag the two or three numbers you trust least and
why. Say plainly that a first fair value is rough and that the `single-name` skill makes a
decision-grade one.

Ask once: confirm the table, or name the rows to change or skip. Fair values and tiers are the one
place a confirmation is required, because they decide what trips. Then, for each confirmed row:

```
longview tracker set SYM --name "Company" --bucket Compounder --type ADD --sleeves KEY --fair 260 --tier "starter=260" --tier "fat pitch=235" --anchor "24.0x (5-year median trailing P/E) × $10.81 (FY2025 diluted EPS)"
```

`--type` is ADD if held, ENTRY if not. The command writes `context/levels.yaml` and the name's section
in `context/watch-config.md` together and checks that they agree. Names skipped or without usable data
go in with `--pending --reason "..."`. A symbol with no price and no filings is not added; note it under
"Considered, not included" in `context/watch-config.md`.

Write each armed name's `context/watchlist.md` entry (View, What would make me wrong, Monitor) from the
same output and tell them the entries are drafts to edit.

If EDGAR is unavailable, leave every name `pending`; each gets a queue item below. Do not propose a fair
value from memory.

Then put the follow-up work where the workspace will do it: open an item in `context/research-queue.md`
for each held name left pending without levels and each number you said you trust least, a `single-name`
workup with why it matters in a few words, and one changelog line. Opening a queue item is a small
update, not a structural change. Give the first item the usual window and name a brief date for each of
the rest, one brief apart after the first comes due, so the do-or-kill rule works them one per brief.

## 7. Check and show

Run `longview validate` and fix every problem it reports (it names the file and the rule). Then run
`longview daily --no-commit` and read its tables against what you entered: each sleeve's cash and total
should match the broker's figures to within a day's move. Fix what does not match before showing
anything. Show the result: what the tracker sees, any trip, any failed fetch.

## 8. Scheduling

State the default and let them change it: "I'll schedule the brief for 07:00 on weekdays and the watch
after the close. Say another time, or no." On anything but a no, do all of it, with HH:MM as 07:00 or the time they named:

1. The scheduler needs a `longview` that stays put when the plugin updates. If `command -v longview`
   points into a plugin folder or finds nothing, run the README's
   `uv tool install "longview[yfinance] @ git+https://github.com/jaigt/longview"`.
2. Run `longview schedule install --morning HH:MM --load`. It writes the job files, loads them, and
   prints the commands that remove them. Pass the installed copy with `--longview PATH` if the plugin's
   copy is still first on PATH.
3. Tell them in two or three sentences, then repeat the removal commands. What runs when: the morning
   job on weekdays at their time, and the model-free watch after the US close (install's notes give its
   local time). Install's `morning job:` line says whether the morning run includes Claude Code. When it
   does, the morning run writes the whole brief and each run uses their Claude account like any session;
   it runs with a fixed permission list (`longview schedule permissions` prints it) and cannot change
   levels, holdings or config. It can search the web and read sec.gov pages; `--no-web` turns that off,
   and `--agent off` gives the tables only.

On a harness with its own scheduled tasks (Cowork, the Claude desktop app), a scheduled task can run the
morning-brief skill instead. The weekly screens are run on request or as a scheduled task of the
harness. Do not invent steps for a harness.

## 9. Finish

Unless they said they are done for now, write the first brief: follow the `morning-brief` skill from
`longview daily` (step 7 was the dry run). Then end with a short list: what was set up, what is pending
and why, and the queue items with the brief each comes due in. Offer in one sentence to run
`single-name` now on the one that matters most, and say the queue will get to the rest.
