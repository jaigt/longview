#!/bin/sh
# PreToolUse guard for MCP tools that could place, change or simulate trades. The matcher in hooks.json
# starts it for every tool of a server whose name looks like a broker (schwab, alpaca, broker, trading,
# ...) and for any MCP tool whose name carries a trade word (buy, sell, order, trade, position, execute,
# submit, cancel, transfer, ...); other tools never reach it. Inside a longview workspace such a tool is
# denied unless its name is plainly read-only: it starts with a read verb and then either holds no action
# word, as a token or run together (`list_orders` passes; `get_quote_then_execute` and `get_placeorder`
# do not), or is nothing but a known noun phrase (`get_closed_positions`, `get_order_by_id`,
# `get_previous_close`; but not `get_order_and_cancel`). On a server that does not look like a broker, a
# name with no finance word that names something besides a general verb also passes (`execute_query`,
# `cancel_workflow_run`; not a bare `execute` or `cancel_all`). Unknown is denied: if the hook input
# cannot be parsed the working directory decides, and a tool whose name cannot be read is refused inside
# a workspace. Outside a workspace it exits at once.
. "$(dirname -- "$0")/common.sh"
input=$(cat)
cwd=$(json_get cwd)
find_ws "${cwd:-$PWD}" >/dev/null || find_ws "$PWD" >/dev/null || exit 0
tool=$(json_get tool_name); parsed=$?

deny() {
  printf '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "%s"}}\n' "$(json_escape "$1")"
  exit 0
}

if [ "$parsed" -ne 0 ] || [ -z "$tool" ]; then
  deny "longview is research only, and this tool call could not be identified, so it is refused inside a longview workspace."
fi

name=$(printf '%s' "${tool##*__}" | sed 's/\([a-z0-9]\)\([A-Z]\)/\1_\2/g' | tr 'A-Z-' 'a-z_')
server=${tool#mcp__}; server=$(printf '%s' "${server%__*}" | tr 'A-Z' 'a-z')
readonly_prefix='^(get|list|read|search|describe|show|fetch|query|lookup|find|view|analyze|analyse|calculate|compare|scan|check|summarize|summarise|estimate|score|screen)_'
# Unambiguous action stems match anywhere, including run together (bulkcancel, autoclose); short words
# that also occur inside harmless names (new/news, set/asset, fund/fundamentals) match only as whole tokens.
action='execut|place|submit|send|creat|cancel|close|modif|replac|amend|updat|delet|reset|remov|appl[yi]|simulat|liquidat|exercis|transfer|withdraw|deposit|buy|sell|rebalanc|paper_?trad|(^|_)(new|open|fund|run|do|make|set|add|paper|short|cover|trade|order)(_|$)|(new|open|market|limit|stop)_?(order|trade|position)'
# Read names that hold an action stem only inside a noun. Anchored at both ends so the noun phrase is the
# whole rest of the name: a second verb cannot hide behind it (get_order_and_cancel, check_and_open_position).
noun_phrase="${readonly_prefix}((all|my|account|recent|previous|daily|current|latest|last|open|closed|filled|pending|executed|cancell?ed|exercised|stop_loss|option|stock)_)*(orders?|trades?|positions?|options?|close|buying_power|liquidation_value|short_interest|short_volume)(_(by_id|history|price|prices|value|status|details|summary|confirmations|count|ids))*\$"
broker='schwab|alpaca|ibkr|robinhood|fidelity|webull|tastywork|coinbase|kraken|binance|broker|trad(e|ing|ier)'
# On a server that does not look like a broker the matcher's general verbs (cancel, submit, place,
# execute, transfer) also catch tools that have nothing to do with money (cancel_workflow_run,
# maps_place_details, execute_query). Those pass when the name has no finance word and names something
# besides the verb; a bare `execute` or `cancel_all` could be anything and stays refused. The server's
# name counts too: `execute_plan` on a server called `orders` is refused.
finance='buy|sell|order|trad|rebalanc|portfolio|position|stock|share|equit|option|bracket|(^|_)oco(_|$)|stop_?loss|margin|liquidat|exercis|cash|fund|money|securit|holding|account|quote|ticker|symbol|price|market|crypto|coin|wire|payment|strateg|backtest|allocation'
generic='execute|submit|place|cancel|transfer|withdraw|deposit|short|send|close|run|do|all|everything|now|batch|bulk|mass|auto|multi|pending|quick'

if printf '%s' "$name" | grep -Eq "$readonly_prefix"; then
  if ! printf '%s' "$name" | grep -Eq "$action" || printf '%s' "$name" | grep -Eq "$noun_phrase"; then
    exit 0
  fi
fi
if ! printf '%s' "$server" | grep -Eq "$broker" && ! printf '%s' "${server}_${name}" | grep -Eq "$finance" \
   && [ -n "$(printf '%s' "$name" | tr '_' '\n' | grep -Evx "$generic" | head -n 1)" ]; then
  exit 0
fi
deny "longview is research only: $tool looks like it places, changes or simulates trades or portfolios, and longview workspaces refuse such tools. Describe the trade to the person instead; they place any order themselves."
