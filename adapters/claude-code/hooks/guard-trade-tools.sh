#!/bin/sh
# PreToolUse on MCP tools whose names mention buying, selling, orders, trades, rebalancing or
# portfolios (the matcher in hooks.json pre-filters, so other tools never start this script). Inside
# a longview workspace such a tool is denied unless its name is plainly read-only: it starts with a
# read-only verb and contains no action word, whether as a separate token or run together with another
# word (so `list_orders` passes, and `get_quote_then_execute` or `get_placeorder` do not). Unknown is denied: if the hook input cannot be parsed,
# the working directory decides, and a tool whose name cannot be read is refused inside a workspace.
# Outside a workspace it exits at once.
. "$(dirname -- "$0")/common.sh"
input=$(cat)
tool=$(json_get tool_name); parsed=$?
cwd=$(json_get cwd)
find_ws "${cwd:-$PWD}" >/dev/null || find_ws "$PWD" >/dev/null || exit 0

deny() {
  printf '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "%s"}}\n' "$(json_escape "$1")"
  exit 0
}

if [ "$parsed" -ne 0 ] || [ -z "$tool" ]; then
  deny "longview is research only, and this tool call could not be identified, so it is refused inside a longview workspace."
fi

name=$(printf '%s' "${tool##*__}" | sed 's/\([a-z0-9]\)\([A-Z]\)/\1_\2/g' | tr 'A-Z-' 'a-z_')
readonly_prefix='^(get|list|read|search|describe|show|fetch|query|lookup|find|view|analyze|analyse|calculate|compare|scan|check|summarize|summarise|estimate|score|screen)_'
action='(^|_)(execute|place|submit|send|create|new|open|close|cancel|modify|replace|amend|update|delete|reset|fund|run|do|make|set|add|remove|apply|simulate|paper|short|cover|trade|order|rebalance)(_|$)|execut|submit|buy|sell|rebalanc|simulat|paper_?trad|(place|create|new|send|open|close|cancel|modify|market|limit|stop)_?(order|trade|position)'
if printf '%s' "$name" | grep -Eq "$readonly_prefix" && ! printf '%s' "$name" | grep -Eq "$action"; then
  exit 0
fi
deny "longview is research only: $tool looks like it places, changes or simulates trades or portfolios, and longview workspaces refuse such tools. Describe the trade to the person instead; they place any order themselves."
