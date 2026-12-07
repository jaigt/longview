#!/bin/sh
# PreToolUse on MCP tools whose names mention buying, selling, orders, trades, rebalancing or
# portfolios (the matcher in hooks.json pre-filters, so other tools never start this script). Inside
# a longview workspace, a tool that places or simulates a trade is denied; read-only tools such as
# get_portfolio pass. Outside a workspace it exits at once.
. "$(dirname -- "$0")/common.sh"
input=$(cat)
tool=$(json_str tool_name)
[ -n "$tool" ] || exit 0
cwd=$(json_str cwd)
find_ws "${cwd:-$PWD}" >/dev/null || exit 0

name=$(printf '%s' "${tool##*__}" | tr 'A-Z' 'a-z')
case "$name" in
  get_*|list_*|read_*|search_*|describe_*|show_*|fetch_*|query_*) exit 0 ;;
esac
if printf '%s' "$name" | grep -Eq \
  '(execute|place|submit|cancel|modify|replace|amend|close)_?(buy|sell|order|trade|position)|(^|_)(buy|sell|trade)(_|s?$)|rebalanc|(create|delete|update|reset|fund)_?portfolio|paper_?trad'; then
  reason="longview is research only: $tool places or simulates trades, and longview workspaces refuse trade tools. Describe the trade to the person instead; they place any order themselves."
  printf '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "%s"}}\n' "$(json_escape "$reason")"
fi
exit 0
