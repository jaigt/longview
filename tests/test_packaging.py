"""The Claude Code plugin, the Cowork plugin source and the hook scripts, checked offline.

The hooks are run with a stand-in `bin/longview` (CLAUDE_PLUGIN_ROOT points at a temp folder), so the
tests check their wiring, not the CLI they call."""
import json
import os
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
