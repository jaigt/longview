#!/bin/sh
# SessionStart: when the session starts inside a longview workspace, one status line (last daily run
# and its result, reviews due, alerts-log lines not yet in a brief) shown to the person and added to
# Claude's context. Outside a workspace it exits at once.
. "$(dirname -- "$0")/common.sh"
input=$(cat)
cwd=$(json_get cwd)
root=$(find_ws "${cwd:-$PWD}") || exit 0

line=$("$(longview_bin)" status --workspace "$root" 2>&1 | tail -n 1)
[ -n "$line" ] || exit 0
esc=$(json_escape "$line")
printf '{"systemMessage": "%s", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "%s"}}\n' "$esc" "$esc"
