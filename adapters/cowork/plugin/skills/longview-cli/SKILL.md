---
name: longview-cli
description: Installs and checks the longview command-line tool inside this environment, from the wheel bundled with the plugin. Use it before any other longview skill runs a `longview` command, whenever `longview` is reported as "command not found", or when the person asks to set up, update or check longview in Cowork.
---

# The longview CLI in this environment

Every longview skill runs `longview ...` commands. In Cowork the CLI is not installed with the plugin;
it ships as a Python wheel in this plugin's `vendor/` folder, and you install it into the session.

## 1. Is it there?

Run `longview --help`. If it prints the command list, stop here and go back to the task.

## 2. Find the wheel

The plugin folder is `${CLAUDE_PLUGIN_ROOT}`. If that text was not replaced with a path, find the
folder that holds this skill and go two levels up, or run:

```
find / -name 'longview-*.whl' -path '*vendor*' 2>/dev/null | head -1
```

## 3. Install it

Python 3.11 or newer is required (`python3 --version`). Prefer uv when it is present:

```
uv tool install --force "longview[yfinance] @ file://WHEEL"
```

Otherwise:

```
python3 -m pip install --user --upgrade "longview[yfinance] @ file://WHEEL"
```

where WHEEL is the absolute path from step 2 (it starts with `/`, so the URL has three slashes). Both fetch PyYAML and yfinance from PyPI. If the install
cannot reach PyPI, say so plainly: the environment has no network access to PyPI, and longview cannot
run here. If `longview` is still not found, run it as `python3 -m longview.cli` instead, or add
`~/.local/bin` to PATH for the command.

## 4. Check the data sources

Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/check-environment.sh"` (same folder rule as step 2) and report
its lines as they are. A host marked BLOCKED means the commands that use it fail here: Yahoo Finance
for every price, data.sec.gov and www.sec.gov for fundamentals, filings and past P/E. Do not work around
a blocked host with web search results; a number without the CLI's evidence id fails the brief check.

## Limits in Cowork

- There are no hooks here: run `longview validate` yourself after editing any file of record.
- The installed CLI may not survive the session. Check with step 1 at the start of each session.
- Scheduling: the model-free `longview daily` and `longview watch` jobs need a scheduler on the
  person's own computer (`longview schedule install`, see the README). A Cowork scheduled task can run
  the morning-brief skill.
