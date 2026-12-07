# Cowork checklist

Nothing below has been verified inside Cowork. Run it once in a Cowork session, with the plugin built by
`uv run python adapters/cowork/build.py` and uploaded, and a test folder selected (not your real one).

1. **Plugin loads.** Ask "what longview skills do you have?" Expect eight: the seven shared skills plus
   `longview-cli`. If Cowork refuses the upload, note its message.
2. **Python and uv.** Ask Claude to run `python3 --version` and `uv --version`. longview needs Python
   3.11 or newer; uv is optional (pip works).
3. **Network.** Ask Claude to run the plugin's `scripts/check-environment.sh` (the `longview-cli` skill
   does this). Record each line. The hosts that matter:
   - `pypi.org` and `files.pythonhosted.org`: installing the CLI's dependencies;
   - `query1.finance.yahoo.com`, `fc.yahoo.com`: every price;
   - `data.sec.gov`, `www.sec.gov`: fundamentals, filings, past P/E, the divergence screen.
4. **Install.** Ask "set up longview". Expect the `longview-cli` skill to install the wheel and
   `longview --help` to work. Note whether it used uv or pip.
5. **A real fetch.** In the test folder: `longview init .`, then `longview quotes fetch SPY`. Expect a
   close with an evidence id. Then set a contact (`export LONGVIEW_SEC_CONTACT="Your Name you@example.com"`)
   and run `longview edgar fundamentals AAPL`. Expect a table of annual figures.
6. **Files persist.** Check on your own computer that the test folder now holds `longview.yaml` and
   `state/evidence.jsonl`.
7. **Next session.** Start a new Cowork session and run `longview --help` again. If it is gone, the
   CLI is reinstalled each session (the `longview-cli` skill handles that, at the cost of a minute).
8. **Scheduled task.** Optional: create a Cowork scheduled task that runs the morning-brief skill in
   the test folder, and see whether it can run `longview daily`.

If step 3 shows Yahoo or the SEC as BLOCKED and Cowork offers no way to allow them, longview's data
commands cannot run in Cowork. The skills can still work from a workspace whose `longview daily` runs on
your own computer (installed with `uv tool install`, scheduled with `longview schedule install`),
writing into a folder Cowork also has open.
