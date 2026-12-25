"""The Claude Code plugin, the Cowork plugin source and the hook scripts, checked offline.

The hooks are run with a stand-in `bin/longview` (CLAUDE_PLUGIN_ROOT points at a temp folder), so the
tests check their wiring, not the CLI they call."""
import json
import os
import re
import stat
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
HOOKS = REPO / "adapters" / "claude-code" / "hooks"


def test_versions_and_names_agree():
    version = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["version"]
    cc = json.loads((REPO / ".claude-plugin" / "plugin.json").read_text())
    cw = json.loads((REPO / "adapters" / "cowork" / "plugin" / ".claude-plugin" / "plugin.json").read_text())
    market = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
    assert cc["version"] == cw["version"] == version
    assert cc["name"] == cw["name"] == market["plugins"][0]["name"] == "longview"
    assert market["plugins"][0]["source"] == "./"


def test_every_skill_folder_matches_its_name():
    for d in (REPO / "skills").iterdir():
        fm = yaml.safe_load((d / "SKILL.md").read_text().split("---")[1])
        assert fm["name"] == d.name and fm["description"]


def test_hook_commands_point_at_executable_scripts():
    cfg = json.loads((REPO / "adapters" / "claude-code" / "hooks.json").read_text())
    for event, groups in cfg["hooks"].items():
        for g in groups:
            for h in g["hooks"]:
                rel = h["command"].replace('"${CLAUDE_PLUGIN_ROOT}"/', "")
                p = REPO / rel
                assert p.is_file() and p.stat().st_mode & stat.S_IXUSR, (event, rel)
    assert (REPO / "bin" / "longview").stat().st_mode & stat.S_IXUSR


@pytest.fixture
def plugin_root(tmp_path):
    """A plugin root whose bin/longview records its arguments and answers like the CLI."""
    root = tmp_path / "plugin"
    (root / "bin").mkdir(parents=True)
    fake = root / "bin" / "longview"
    fake.write_text('#!/bin/sh\necho "$@" >> "$(dirname "$0")/calls"\n'
                    'case "$1" in\n'
                    '  status) echo "longview · daily 2026-03-02 ok · reviews due: 1 (AAA)" ;;\n'
                    '  validate) [ -f "$(dirname "$0")/fail" ] && { echo "context/levels.yaml: levels.bucket: bad"; exit 1; } ;;\n'
                    'esac\nexit 0\n')
    fake.chmod(0o755)
    return root


def hook(name, payload, plugin_root):
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(plugin_root)}
    r = subprocess.run(["sh", str(HOOKS / name)], input=json.dumps(payload), capture_output=True, text=True,
                       env=env, timeout=30)
    return r.returncode, r.stdout, r.stderr


@pytest.fixture
def workspace(tmp_path):
    ws = tmp_path / "my ws"
    (ws / "context").mkdir(parents=True)
    (ws / "longview.yaml").write_text("version: 1\n")
    return ws


def test_hooks_do_nothing_outside_a_workspace(tmp_path, plugin_root):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    for name, payload in [
        ("validate-on-edit.sh", {"cwd": str(outside), "tool_input": {"file_path": str(outside / "x.md")}}),
        ("guard-trade-tools.sh", {"cwd": str(outside), "tool_name": "mcp__broker__execute_buy"}),
        ("session-status.sh", {"cwd": str(outside)}),
    ]:
        assert hook(name, payload, plugin_root) == (0, "", ""), name
    assert not (plugin_root / "bin" / "calls").exists()        # the CLI was never started


def test_validate_hook_feeds_problems_back(workspace, plugin_root):
    payload = {"cwd": str(workspace), "tool_name": "Edit",
               "tool_input": {"file_path": str(workspace / "context" / "levels.yaml")}}
    assert hook("validate-on-edit.sh", payload, plugin_root) == (0, "", "")
    (plugin_root / "bin" / "fail").write_text("")
    code, out, err = hook("validate-on-edit.sh", payload, plugin_root)
    assert code == 2 and "levels.bucket: bad" in err
    assert f"validate --workspace {workspace}" in (plugin_root / "bin" / "calls").read_text()
    rel = {"cwd": str(workspace), "tool_input": {"file_path": "context/levels.yaml"}}
    assert hook("validate-on-edit.sh", rel, plugin_root)[0] == 2


@pytest.mark.parametrize("tool,denied", [
    ("mcp__defeatbeta-api__execute_buy", True), ("mcp__defeatbeta-api__execute_sell", True),
    ("mcp__defeatbeta-api__run_rebalance", True), ("mcp__defeatbeta-api__create_portfolio", True),
    ("mcp__broker__placeOrder", True), ("mcp__broker__get_portfolio", False),
    ("mcp__broker__list_orders", False),
])
def test_guard_denies_trade_tools_inside_a_workspace(workspace, plugin_root, tool, denied):
    code, out, _ = hook("guard-trade-tools.sh", {"cwd": str(workspace / "context"), "tool_name": tool}, plugin_root)
    assert code == 0
    if denied:
        decision = json.loads(out)["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny" and tool in decision["permissionDecisionReason"]
    else:
        assert out == ""


def test_session_status_line(workspace, plugin_root):
    code, out, _ = hook("session-status.sh", {"cwd": str(workspace / "context"), "hook_event_name": "SessionStart"},
                        plugin_root)
    data = json.loads(out)
    assert code == 0 and data["systemMessage"] == "longview · daily 2026-03-02 ok · reviews due: 1 (AAA)"
    assert data["hookSpecificOutput"]["additionalContext"] == data["systemMessage"]


def _denied(out):
    return bool(out) and json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.parametrize("tool", [
    "mcp__broker__create_order", "mcp__broker__new_order", "mcp__broker__send_order", "mcp__broker__open_position_trade",
    "mcp__broker__market_order", "mcp__broker__orderEntry", "mcp__x__get_quote_and_execute_trade",
    "mcp__x__portfolio_optimizer_apply", "mcp__x__simulate_trade", "mcp__x__paperTrade",
    "mcp__x__get_quote_then_execute", "mcp__x__get_placeorder", "mcp__x__get_executetrade", "mcp__x__fetch_and_buy",
    "mcp__x__list_orders_and_cancel", "mcp__x__get_portfolio_rebalanced", "mcp__x__show_sellorder",
    "mcp__x__get_orders_bulkcancel_all", "mcp__x__get_portfolio_autoclose_all", "mcp__x__get_orders_massupdate",
    "mcp__x__list_orders_autosubmit", "mcp__x__get_portfolio_liquidation_run",
    "mcp__alpaca__close_all_positions", "mcp__alpaca__close_position", "mcp__alpaca__exercise_options_position",
    "mcp__x__liquidate_position", "mcp__x__check_and_open_position", "mcp__x__scan_and_open_positions",
    "mcp__x__get_portfolio_and_open_position", "mcp__x__get_order_history_and_cancel",
])
def test_guard_denies_by_default(workspace, plugin_root, tool):
    code, out, _ = hook("guard-trade-tools.sh", {"cwd": str(workspace), "tool_name": tool}, plugin_root)
    assert code == 0 and _denied(out), tool
    assert guard(tool, workspace, plugin_root), tool      # and the hooks.json matcher lets it reach the script


def _guard_matcher():
    cfg = json.loads((REPO / "adapters" / "claude-code" / "hooks.json").read_text())
    [group] = [g for g in cfg["hooks"]["PreToolUse"] if "guard-trade-tools.sh" in g["hooks"][0]["command"]]
    return re.compile(group["matcher"])


def guard(tool, workspace, plugin_root):
    """True when Claude Code would refuse the call: the hooks.json matcher fires on the full tool name
    (searched, as Claude Code tests it) and the script then denies."""
    if not _guard_matcher().search(tool):
        return False
    code, out, _ = hook("guard-trade-tools.sh", {"cwd": str(workspace), "tool_name": tool}, plugin_root)
    assert code == 0
    return _denied(out)


READ_TOOLS = [
    "get_closed_positions", "list_closed_positions", "get_closed_orders", "get_order", "get_order_by_id", "get_trade",
    "get_trade_confirmations", "get_buying_power", "get_exercised_options", "get_liquidation_value", "get_close_price",
    "get_previous_close", "get_daily_close", "get_account_positions", "get_positions", "get_option_positions",
    "get_position", "get_portfolio_history", "get_orders", "get_open_orders", "get_open_positions", "get_open_position",
    "list_open_orders", "get_order_history", "get_portfolio_summary", "list_trades", "analyze_portfolio",
    "get_transactions", "get_balances", "get_quotes", "get_price_history", "get_market_hours", "get_movers",
    "get_fundamentals", "list_accounts", "get_auth_status", "get_option_chain", "get_stop_loss_orders",
    "get_short_interest", "getOpenOrders", "GetClosedPositions",
]


@pytest.mark.parametrize("server", ["x", "schwab", "claude_ai_Alpaca"])
@pytest.mark.parametrize("name", READ_TOOLS)
def test_guard_lets_broker_read_tools_through(workspace, plugin_root, server, name):
    assert not guard(f"mcp__{server}__{name}", workspace, plugin_root)


@pytest.mark.parametrize("tool", [
    "mcp__x__execute", "mcp__x__submit_bracket", "mcp__x__place_oco", "mcp__x__cancel_all", "mcp__x__set_stop_loss",
    "mcp__x__short_stock", "mcp__x__transfer_cash", "mcp__x__withdraw_funds", "mcp__x__get_quote_then_execute",
    "mcp__broker__placeOrder", "mcp__x__CancelAll", "mcp__x__placeOCO", "mcp__x__shortStock", "mcp__x__setStopLoss",
    "mcp__x__close_position", "mcp__x__close_all_positions", "mcp__x__exercise_option", "mcp__x__liquidate_all",
    "mcp__x__deposit_funds", "mcp__x__enable_margin", "mcp__x__oco", "mcp__x__bulkPlace",
])
def test_guard_matcher_reaches_action_tools_on_any_server(workspace, plugin_root, tool):
    assert _guard_matcher().search(tool) and guard(tool, workspace, plugin_root), tool


@pytest.mark.parametrize("server", ["x", "broker"])
@pytest.mark.parametrize("name", [
    "check_and_open_position", "scan_and_open_positions", "get_portfolio_and_open_position",
    "get_order_history_and_cancel", "get_closed_positions_and_close", "get_previous_close_position",
    "get_buying_power_and_buy", "get_order_and_cancel", "get_trade_and_execute", "get_option_and_exercise",
    "get_open_position_then_close", "get_orders_by_id_cancel",
])
def test_guard_noun_phrases_cannot_hide_a_second_verb(workspace, plugin_root, server, name):
    assert guard(f"mcp__{server}__{name}", workspace, plugin_root), name


@pytest.mark.parametrize("server", [
    "schwab", "alpaca", "ibkr", "IBKR", "interactive-brokers", "robinhood", "tradier", "etrade", "fidelity",
    "tastytrade", "tastyworks", "webull", "questrade", "trading212", "Trading212", "coinbase", "kraken", "binance",
    "brokerage", "claude_ai_Schwab", "plugin_foo_robinhood",
])
def test_guard_covers_every_tool_of_a_broker_server(workspace, plugin_root, server):
    # names without a trade word: only the server name brings them to the script
    assert guard(f"mcp__{server}__create_watchlist", workspace, plugin_root)
    assert guard(f"mcp__{server}__execute_query", workspace, plugin_root)
    assert not guard(f"mcp__{server}__get_watchlists", workspace, plugin_root)


@pytest.mark.parametrize("tool,denied", [
    ("mcp__gmail__create_draft", False), ("mcp__github__create_issue", False), ("mcp__gmail__send_message", False),
    ("mcp__obsidian__execute_template", False), ("mcp__sqlite__execute_query", False),
    ("mcp__playwright__browser_select_option", False), ("mcp__claude-artifacts__db_str_replace", False),
    ("mcp__x__create_draft", False), ("mcp__protocols__update_protocol", False), ("mcp__a__broker", False),
    ("mcp__sqlite__execute_trade", True), ("mcp__obsidian__execute_template_and_buy", True),
    ("mcp__github__cancel_workflow_run", False), ("mcp__github__submit_pending_pull_request_review", False),
    ("mcp__maps__maps_place_details", False), ("mcp__x__execute", True), ("mcp__x__cancel_all", True),
    ("mcp__x__execute_strategy", True), ("mcp__x__submit_payment", True), ("mcp__x__check_and_submit_order", True),
    ("mcp__schwab__cancel_workflow_run", True), ("mcp__orders-api__execute_plan", True),
    ("mcp__my_portfolio__submit_review", True), ("mcp__x__close_all", True), ("mcp__x__closeAll", True),
    ("mcp__playwright__browser_close", False), ("mcp__github__close_issue", False),
    ("mcp__x__get_close_price", False), ("mcp__x__get_previous_close", False),
])
def test_guard_on_servers_that_are_not_brokers(workspace, plugin_root, tool, denied):
    assert guard(tool, workspace, plugin_root) == denied, tool


@pytest.mark.parametrize("tool", ["mcp__x__get_portfolio_summary", "mcp__x__list_trades", "mcp__x__analyze_portfolio",
                                  "mcp__alpaca__get_positions", "mcp__alpaca__get_portfolio", "mcp__alpaca__list_orders",
                                  "mcp__alpaca__get_order_history", "mcp__alpaca__get_open_position",
                                  "mcp__schwab__get_open_orders"])
def test_guard_allows_plainly_read_only_tools(workspace, plugin_root, tool):
    assert hook("guard-trade-tools.sh", {"cwd": str(workspace), "tool_name": tool}, plugin_root) == (0, "", "")


def test_guard_ignores_fields_nested_in_tool_arguments(workspace, plugin_root, tmp_path):
    # a tool argument that imitates top-level fields must not change which tool or folder is judged
    payload = {"tool_input": {"note": {"tool_name": "mcp__x__get_quote", "cwd": str(tmp_path)}},
               "cwd": str(workspace), "tool_name": "mcp__broker__execute_buy"}
    code, out, _ = hook("guard-trade-tools.sh", payload, plugin_root)
    assert code == 0 and _denied(out)
    payload = {"cwd": str(workspace), "tool_name": "mcp__broker__execute_buy",
               "tool_input": {"text": '"tool_name": "mcp__x__get_quote", "cwd": "/"'}}
    assert _denied(hook("guard-trade-tools.sh", payload, plugin_root)[1])


def test_guard_fails_closed_on_unreadable_input(workspace, plugin_root):
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(plugin_root)}
    r = subprocess.run(["sh", str(HOOKS / "guard-trade-tools.sh")], input="{not json", capture_output=True, text=True,
                       env=env, cwd=str(workspace), timeout=30)
    assert r.returncode == 0 and _denied(r.stdout)
    r = subprocess.run(["sh", str(HOOKS / "guard-trade-tools.sh")], input="{not json", capture_output=True, text=True,
                       env=env, cwd=str(workspace.parent), timeout=30)
    assert (r.returncode, r.stdout) == (0, "")     # outside a workspace it still does nothing


def test_json_helper_never_imports_from_the_working_directory(workspace, plugin_root):
    # a json.py planted in the project must not run when the hook parses its input
    (workspace / "json.py").write_text("open('PWNED', 'w').write('x')\nraise SystemExit(0)\n")
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(plugin_root)}
    r = subprocess.run(["sh", str(HOOKS / "guard-trade-tools.sh")],
                       input=json.dumps({"cwd": str(workspace), "tool_name": "mcp__broker__execute_buy"}),
                       capture_output=True, text=True, env=env, cwd=str(workspace), timeout=30)
    assert not (workspace / "PWNED").exists() and _denied(r.stdout)


@pytest.mark.parametrize("tool,routed", [
    ("mcp__alpaca__close_all_positions", True), ("mcp__alpaca__close_position", True),
    ("mcp__alpaca__exercise_options_position", True), ("mcp__x__liquidate_position", True),
    ("mcp__alpaca__get_positions", True), ("mcp__x__get_quote", False), ("mcp__x__search_filings", False),
])
def test_hook_matcher_routes_closing_tools_to_the_guard(tool, routed):
    import re
    cfg = json.loads((REPO / "adapters" / "claude-code" / "hooks.json").read_text())
    assert bool(re.search(cfg["hooks"]["PreToolUse"][0]["matcher"], tool)) == routed
