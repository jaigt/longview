import json

import pytest

from conftest import write_quotes

BASE = {"AAA": 95.0, "BBB": 200.0, "CCC": 49.0, "ZZZ": 10.0}


def state(ws):
    return json.loads((ws / "state" / "mos-state.json").read_text())


def test_distance_to_trip_and_near_flag(ws, run):
    q = write_quotes(ws, "q.json", BASE)
    code, out = run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    assert code == 0
    res = json.loads((ws / "o.json").read_text())
    aaa = res["rows"]["AAA"]
    assert aaa["nearest"]["dist"] == pytest.approx(95 / 90 - 1)
    assert aaa["flags"] == ["near"]
    assert res["rows"]["BBB"]["nearest"]["name"] == "starter"  # 190 is closer than 160
    assert "+5.6%" in out and "#### Distance-to-trip — core acct" in out


def test_tripped_flag_and_candidate(ws, run):
    q = write_quotes(ws, "q.json", {**BASE, "AAA": 88.0})
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "- **AAA** starter ≤ $90 — spot $88.00 (spot ≤ level) · `trip 1/3`" in out
    assert "WORK THE ON-TRIP CHECKLIST" in out


def test_moved_and_quiet_flags(ws, run):
    q1 = write_quotes(ws, "q1.json", BASE)
    run("render", "--quotes", q1, "--date", "2026-03-02", "--commit")
    # BBB +5% vs last commit -> moved; CCC unchanged and far from its tier -> quiet
    q2 = write_quotes(ws, "q2.json", {**BASE, "BBB": 210.0, "CCC": 60.0})
    run("render", "--quotes", write_quotes(ws, "q1b.json", {**BASE, "CCC": 60.0}), "--date", "2026-03-02", "--commit")
    run("render", "--quotes", q2, "--date", "2026-03-03", "--json", str(ws / "o.json"))
    rows = json.loads((ws / "o.json").read_text())["rows"]
    assert rows["BBB"]["flags"] == ["moved"]
    assert rows["CCC"]["flags"] == ["quiet"]
    assert rows["AAA"]["flags"] == ["near"]


def test_clock_advance_same_day_idempotent_and_reset(ws, run):
    key = "AAA|starter"
    trip = write_quotes(ws, "t.json", {**BASE, "AAA": 88.0})
    ok = write_quotes(ws, "ok.json", BASE)
    run("render", "--quotes", trip, "--date", "2026-03-02", "--commit")
    assert state(ws)["clocks"][key]["count"] == 1
    run("render", "--quotes", trip, "--date", "2026-03-02", "--commit")  # re-run same day
    assert state(ws)["clocks"][key]["count"] == 1
    run("render", "--quotes", trip, "--date", "2026-03-03", "--commit")
    assert state(ws)["clocks"][key]["count"] == 2
    _, out = run("render", "--quotes", ok, "--date", "2026-03-04", "--commit")
    assert state(ws)["clocks"][key]["count"] == 2  # cumulative, not consecutive
    assert "`trip 2/3` (starter, not today)" in out
    # a clock_reset after the last count zeroes it, then today's trip counts once
    lv = (ws / "levels.yaml").read_text().replace("2026-01-01", "2026-03-05")
    (ws / "levels.yaml").write_text(lv)
    run("render", "--quotes", trip, "--date", "2026-03-06", "--commit")
    c = state(ws)["clocks"][key]
    assert c["count"] == 1 and c["count_since"] == "2026-03-05" and c["dates"] == ["2026-03-06"]


def test_at_three_message(ws, run):
    trip = write_quotes(ws, "t.json", {**BASE, "AAA": 88.0})
    for d in ("2026-03-02", "2026-03-03", "2026-03-04"):
        _, out = run("render", "--quotes", trip, "--date", d, "--commit")
    assert "AT 3: log the pass, reset the clock" in out


def test_sizing_headroom_from_holdings(ws, run):
    q = write_quotes(ws, "q.json", BASE)
    run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    sz = json.loads((ws / "o.json").read_text())["sizing"]["core"]
    total = 95 + 600 + 1000  # AAA + BBB + ZZZ, cash excluded
    assert sz["_sleeve"] == {"value": total, "cash": 50.0}
    aaa = sz["AAA"]
    assert aaa["weight"] == pytest.approx(95 / total)
    assert aaa["headroom_normal"] == pytest.approx(0.08 * total - 95)
    assert aaa["headroom_hard"] == pytest.approx(0.10 * total - 95)
    bbb = sz["BBB"]  # 600/1695 = 35% > 25% hard
    assert bbb["headroom_normal"] == 0.0 and bbb["over_hard"] is True


def test_bite_math(ws, run):
    q = write_quotes(ws, "q.json", BASE)  # CCC 49 is -2% vs fair 50 -> Compounder at/below fair
    _, out = run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    s = json.loads((ws / "o.json").read_text())["sizing"]["side"]["CCC"]
    assert s["shares"] == 21 and s["cost"] == pytest.approx(1029)  # ceil(1000/49)
    assert s["under_cap"] is True  # 980 + 1029 = 2009 <= 4000
    assert s["cash_left"] == pytest.approx(5000 - 1029)
    assert "**[Side] CCC** Compounder at/below fair — 21 sh" in out
    assert "#### Deployment — Side (side acct)" in out and "under $4k cap" in out


def test_no_add_suppresses_bite(ws, run):
    lv = (ws / "levels.yaml").read_text().replace("    fair: 50\n", "    fair: 50\n    no_add: [side]\n")
    (ws / "levels.yaml").write_text(lv)
    q = write_quotes(ws, "q.json", BASE)
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "**[Side] CCC**" not in out and "adds closed by a logged decision" in out


def test_works_without_positions(ws, run):
    (ws / "holdings.yaml").unlink()
    q = write_quotes(ws, "q.json", BASE)
    code, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert code == 0
    assert "no positions file supplied, so no bite math" in out
    assert "single names" not in out


def test_watch_dry_run_and_append_only(ws, run):
    q = write_quotes(ws, "q.json", {**BASE, "AAA": 88.0, "BBB": 150.0})
    before = (ws / "alerts-log.md").read_text()
    _, out = run("watch", "--quotes", q, "--date", "2026-03-02")
    assert "dry run — would append" in out
    assert (ws / "alerts-log.md").read_text() == before
    _, out = run("watch", "--quotes", q, "--date", "2026-03-02", "--append-alerts")
    log = (ws / "alerts-log.md").read_text()
    assert log.startswith(before)
    new = log[len(before):].splitlines()
    assert new == ["- 2026-03-02 — AAA $88.00 reached ≤90 trip (Value / ENTRY · starter)",
                   "- 2026-03-02 — BBB $150.00 reached ≤160 trip (Compounder / ADD · fat pitch)"]
    _, out = run("watch", "--quotes", q, "--date", "2026-03-02", "--append-alerts")
    assert (ws / "alerts-log.md").read_text() == log  # not re-appended
    assert "not re-appended" in out


def test_append_adds_missing_newline(ws, run):
    (ws / "alerts-log.md").write_text("- 2026-01-02 — AAA $89.00 reached ≤90 trip (x)")
    q = write_quotes(ws, "q.json", {**BASE, "AAA": 88.0})
    run("watch", "--quotes", q, "--date", "2026-03-02", "--append-alerts")
    lines = (ws / "alerts-log.md").read_text().splitlines()
    assert len(lines) == 2 and lines[0].endswith("(x)")


def test_alerts_log_trip_counts_in_render(ws, run):
    (ws / "alerts-log.md").write_text("- 2026-03-01 — AAA $88.00 reached ≤90 trip (Value / ENTRY · starter)\n")
    q = write_quotes(ws, "q.json", BASE)  # spot above the level, but the after-close watch logged a trip
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "alerts-log trip since last brief" in out


def test_check_ok_and_mismatch(ws, run):
    code, out = run("check")
    assert code == 0 and "agree" in out
    (ws / "prose.md").write_text((ws / "prose.md").read_text().replace("Starter at $90", "Starter at $95"))
    code, out = run("check")
    assert code == 1
    assert "AAA: tier 'starter' level $90 not found" in out
    # extra active section in prose but missing from levels
    (ws / "prose.md").write_text((ws / "prose.md").read_text().replace("## Changelog", "### DDD — Delta\nACTIVE\n\n## Changelog"))
    _, out = run("check")
    assert "DDD: in prose.md Active but missing from levels.yaml" in out


def test_check_runs_on_render(ws, run):
    (ws / "prose.md").write_text((ws / "prose.md").read_text().replace("$160", "$150"))
    q = write_quotes(ws, "q.json", BASE)
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "Tracker warnings" in out and "BBB: tier 'fat pitch' level $160" in out


def test_broker_json_adapter(ws, run):
    import json as j
    pos = {"accounts": [
        {"account": "Acct A1", "positions": [
            {"symbol": "AAA", "asset_type": "EQUITY", "quantity": 10, "market_value": 950, "average_price": 80},
            {"symbol": "ETFX", "asset_type": "ETF", "quantity": 1, "market_value": 5000},
            {"symbol": "MMF", "asset_type": "MUTUAL_FUND", "quantity": 1, "market_value": 40}]},
        {"account": "Acct B2", "positions": [
            {"symbol": "CCC", "asset_type": "EQUITY", "quantity": 20, "market_value": 980, "average_price": 40},
            {"symbol": "MMF", "asset_type": "MUTUAL_FUND", "quantity": 1, "market_value": 3000}]},
        {"account": "Other", "positions": [{"symbol": "AAA", "market_value": 1}]}]}
    (ws / "p.json").write_text(j.dumps(pos))
    q = write_quotes(ws, "q.json", BASE)
    run("render", "--quotes", q, "--positions", str(ws / "p.json"), "--date", "2026-03-02", "--json", str(ws / "o.json"))
    sz = j.loads((ws / "o.json").read_text())["sizing"]
    assert sz["core"]["_sleeve"] == {"value": 950.0, "cash": 40.0}  # ETF excluded, cash split out
    assert sz["side"]["_sleeve"]["cash"] == 3000.0 and sz["side"]["CCC"]["cash_left"] == pytest.approx(3000 - 1029)


def test_symbols_and_clock(ws, run):
    _, out = run("symbols")
    assert out.startswith("symbols to quote: AAA, BBB, CCC")
    q = write_quotes(ws, "q.json", {**BASE, "AAA": 88.0})
    run("render", "--quotes", q, "--date", "2026-03-02", "--commit")
    _, out = run("clock", "AAA|starter", "--set", "2", "--since", "2026-03-01")
    assert "AAA|starter: trip 2/3 since 2026-03-01" in out
