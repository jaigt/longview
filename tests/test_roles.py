"""Core/active roles, the ceiling base, and portfolio-level views."""
import json
from pathlib import Path

import pytest
import yaml

from conftest import write_quotes
from longview.cli import main
from longview.config import ConfigError, load_config
from test_tracker import BASE, _broker, result


def _cfg(ws, **top):
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    for k, v in top.items():
        if k.startswith("sleeve_"):
            _, sk, field = k.split("_", 2)
            cfg["sleeves"][sk][field] = v
        else:
            cfg[k] = v
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg))


def _holdings(ws, text):
    (ws / "holdings.yaml").write_text(text)


def _compute(ws, run, prices=None):
    run("render", "--quotes", write_quotes(ws, "q.json", prices or BASE), "--date", "2026-03-02", "--json", str(ws / "o.json"))
    return result(ws)


def test_role_resolution_order(ws):
    from longview.holdings import load_holdings, resolve_role
    _cfg(ws, core_symbols=["ETFY"], core_asset_types=["etf"])
    cfg = load_config(ws)
    assert resolve_role(cfg, "AAA") == "active"
    assert resolve_role(cfg, "ETFY") == "core"                       # symbol list
    assert resolve_role(cfg, "ETFY", "active") == "active"           # explicit beats the list
    assert resolve_role(cfg, "AAA", "core") == "core"
    assert resolve_role(cfg, "AAA", None, "ETF") == "core"           # asset type, case-insensitive
    assert resolve_role(cfg, "ETFY", None, "STOCK") == "core"        # symbol list beats asset type
    assert resolve_role(cfg, "AAA", None, "STOCK") == "active"
    _holdings(ws, "sleeves:\n  core:\n    - {symbol: ETFY, shares: 1, role: active}\n    - {symbol: AAA, shares: 1, role: core}\n    - {symbol: BBB, shares: 1}\n")
    names = load_holdings(ws / "holdings.yaml", cfg, {})["core"]["names"]
    assert {s: n["role"] for s, n in names.items()} == {"ETFY": "active", "AAA": "core", "BBB": "active"}
    with pytest.raises(ConfigError, match="role must be one of"):
        resolve_role(cfg, "AAA", "satellite")


def test_broker_asset_type_marks_core(ws, run):
    _cfg(ws, core_asset_types=["ETF"])
    p = json.loads(Path(_broker(ws)).read_text())
    p["accounts"][0]["positions"][1]["asset_type"] = "ETF"  # ETFX
    (ws / "p.json").write_text(json.dumps(p))
    run("render", "--quotes", write_quotes(ws, "q.json", BASE), "--positions", str(ws / "p.json"),
        "--date", "2026-03-02", "--json", str(ws / "o.json"))
    assert result(ws)["sizing"]["core"]["base"]["core"] == 500


def test_ceiling_base_excludes_core_and_includes_cash(ws, run):
    _cfg(ws, core_symbols=["ZZZ"])  # ZZZ (1000) becomes core
    sz = _compute(ws, run)["sizing"]["core"]
    assert sz["base"] == {"active": 695, "core": 1000, "cash": 50.0, "ceiling_base": 745}
    assert sz["sleeve"]["total"] == 1745
    aaa = sz["weights"]["AAA"]
    assert aaa["weight"] == aaa["pct_of_sleeve_active"] == pytest.approx(95 / 745)
    assert aaa["headroom_normal"] == 0.0 and aaa["over_hard"] is True  # 95/745 = 12.8% > Deep's 10% hard
    bbb = sz["weights"]["BBB"]  # Growth 20/25%: 600/745 is over, where against 1745 it was 34%
    assert bbb["weight"] == pytest.approx(600 / 745)
    assert "ZZZ" not in sz["weights"]


def test_active_only_sleeve_without_cash_reproduces_old_weights(ws, run):
    _holdings(ws, "sleeves:\n  core:\n    - {symbol: AAA, shares: 1, cost_basis: 80}\n    - {symbol: BBB, shares: 3}\n")
    sz = _compute(ws, run)["sizing"]["core"]
    assert sz["base"]["ceiling_base"] == sz["sleeve"]["total"] == 695
    assert sz["weights"]["AAA"]["weight"] == pytest.approx(95 / 695)
    assert sz["weights"]["BBB"]["weight"] == pytest.approx(600 / 695)


def test_pct_of_portfolio_aggregates_across_sleeves_and_concentration_flag(ws, run):
    # AAA: 1 share in core + 2 in side at $95 = $285 of a $1000 portfolio (cash 100 + 615)
    _holdings(ws, "sleeves:\n  core:\n    - {symbol: AAA, shares: 1}\n    - {symbol: MMF, shares: 100}\n"
                  "  side:\n    - {symbol: AAA, shares: 2}\n    - {symbol: MMF, shares: 615}\n")
    r = _compute(ws, run)
    pf = r["portfolios"]["default"]
    assert pf["total"] == pytest.approx(1000)
    e = pf["active_positions"]["AAA"]
    assert e["mv"] == pytest.approx(285) and e["pct_of_portfolio"] == pytest.approx(0.285)
    assert set(e["sleeves"]) == {"core", "side"} and e["concentrated"] is True
    w = r["sizing"]["core"]["weights"]["AAA"]
    assert w["pct_of_portfolio"] == pytest.approx(0.285) and w["pct_of_sleeve_active"] == pytest.approx(95 / 195)
    # exactly at the level flags; just above it does not
    _cfg(ws, portfolios={"default": {"concentration_level": 0.285}})
    assert _compute(ws, run)["portfolios"]["default"]["active_positions"]["AAA"]["concentrated"] is True
    _cfg(ws, portfolios={"default": {"concentration_level": 0.29}})
    assert _compute(ws, run)["portfolios"]["default"]["active_positions"]["AAA"]["concentrated"] is False


def test_default_concentration_level_is_ten_percent(ws, run):
    assert _compute(ws, run)["portfolios"]["default"]["concentration_level"] == 0.10


def test_two_portfolios_stay_separate(ws, run):
    _cfg(ws, sleeve_core_portfolio="alice", sleeve_side_portfolio="bob")
    _holdings(ws, "sleeves:\n  core:\n    - {symbol: AAA, shares: 1}\n    - {symbol: MMF, shares: 5}\n"
                  "  side:\n    - {symbol: AAA, shares: 2}\n    - {symbol: MMF, shares: 10}\n")
    r = _compute(ws, run)
    a, b = r["portfolios"]["alice"], r["portfolios"]["bob"]
    assert a["sleeves"] == ["core"] and b["sleeves"] == ["side"]
    assert a["total"] == pytest.approx(100) and b["total"] == pytest.approx(200)
    assert a["active_positions"]["AAA"]["pct_of_portfolio"] == pytest.approx(0.95)
    assert b["active_positions"]["AAA"]["pct_of_portfolio"] == pytest.approx(0.95)


def test_active_share_line_with_and_without_target(ws, run):
    _holdings(ws, "sleeves:\n  core:\n    - {symbol: AAA, shares: 1}\n    - {symbol: IDX, shares: 5, role: core}\n    - {symbol: MMF, shares: 5}\n")
    q = write_quotes(ws, "q.json", {**BASE, "IDX": 20.0})
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    line = "Active 47.5% of portfolio"
    assert f"{line} · core 50.0% · cash 2.5% · total $200" in out
    _cfg(ws, portfolios={"default": {"active_target": 0.40}})
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert f"{line} (target 40.0%: **above target**)" in out
    _cfg(ws, portfolios={"default": {"active_target": 0.60}})
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert f"{line} (target 60.0%) ·" in out and "above target" not in out
    assert "Core (no ceilings): IDX $100 (50.0%)" in out


def test_core_positions_carry_no_ceiling_flags_or_adds(ws, run):
    # BBB (600 of 1745) would be over its hard ceiling if active; CCC is inside its add zone in `side`
    _cfg(ws, core_symbols=["BBB", "CCC"])
    r = _compute(ws, run)
    assert "BBB" not in r["sizing"]["core"]["weights"]
    assert "CCC" not in r["sizing"]["side"]["weights"] and "CCC" not in r["sizing"]["side"]["adds"]
    assert r["portfolios"]["default"]["core_positions"]["BBB"]["pct_of_portfolio"] == pytest.approx(600 / (1695 + 50 + 980 + 5000))
    assert "over_hard" not in json.dumps(r["portfolios"])


def test_rendered_tables_carry_the_new_columns(ws, run):
    _, out = run("render", "--quotes", write_quotes(ws, "q.json", BASE), "--date", "2026-03-02")
    assert "| Held | Weight | % of portfolio |" in out and "Ceiling base $" in out
    assert "#### Portfolio default" in out and "| Active position | Value | % of portfolio (flag at 10%)" in out


def test_no_positions_means_no_portfolio_section(ws, run):
    (ws / "holdings.yaml").unlink()
    assert _compute(ws, run)["portfolios"] == {}
    _, out = run("render", "--quotes", write_quotes(ws, "q.json", BASE), "--date", "2026-03-02")
    assert "#### Portfolio" not in out


@pytest.mark.parametrize("portfolios, msg", [
    ({"default": {"concentration_level": 1.5}}, "concentration_level must be a number between 0 and 1"),
    ({"default": {"active_target": -0.1}}, "active_target must be a number between 0 and 1"),
    ({"default": {"concentration_level": "ten"}}, "between 0 and 1"),
    ({"default": {"concentration_lvl": 0.1}}, "unknown key"),
    ({"nobody": {"active_target": 0.5}}, "not the portfolio of any sleeve"),
])
def test_portfolio_config_errors(ws, portfolios, msg):
    _cfg(ws, portfolios=portfolios)
    with pytest.raises(ConfigError, match=msg):
        load_config(ws)


def test_core_lists_must_be_string_lists(ws):
    _cfg(ws, core_symbols="IDX1")
    with pytest.raises(ConfigError, match="core_symbols must be a list"):
        load_config(ws)


def test_config_error_exits_2_through_the_cli(ws, capsys):
    _cfg(ws, portfolios={"default": {"active_target": 2}})
    assert main(["tracker", "--workspace", str(ws), "symbols"]) == 2
    assert "active_target" in capsys.readouterr().err


def test_filings_symbols_skip_core_funds(ws):
    from longview.data import filings as F
    from longview.store import Workspace
    _cfg(ws, core_symbols=["IDX1"], core_asset_types=["ETF"])
    _holdings(ws, "sleeves:\n  core:\n    - {symbol: IDX1, shares: 1}\n    - {symbol: IDX2, shares: 1, role: core}\n"
                  "    - {symbol: IDX3, shares: 1, asset_type: ETF}\n    - {symbol: FRN, shares: 1}\n    - {symbol: MMF, shares: 5}\n")
    cfg = load_config(ws)
    # asset_type decides a role in a broker file only, so IDX3 is active here, as it is in the tracker
    assert F.workspace_symbols(cfg, Workspace(cfg).load_levels()) == ["AAA", "BBB", "CCC", "IDX3", "FRN"]


def test_filings_symbols_keep_a_name_that_is_core_in_one_sleeve_only(ws):
    from longview.data import filings as F
    from longview.store import Workspace
    _cfg(ws)
    _holdings(ws, "sleeves:\n  core:\n    - {symbol: FFF, shares: 1, role: core}\n    - {symbol: AAA, shares: 1, role: core}\n"
                  "  side:\n    - {symbol: FFF, shares: 1}\n")
    cfg = load_config(ws)
    assert F.workspace_symbols(cfg, Workspace(cfg).load_levels()) == ["AAA", "BBB", "CCC", "FFF"]


def test_unmapped_noncore_symbol_is_still_listed():
    from longview.data import filings as F

    class NoMap:
        def cik(self, sym):
            return None

    class Log:
        def add(self, *a, **k):
            return None

    res = F.recent_filings(NoMap(), ["FRN"], 3, None, __import__("datetime").date(2026, 3, 2), Log())
    assert res["not_in_sec_map"] == ["FRN"]
