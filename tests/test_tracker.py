import json
import shutil
from pathlib import Path

import pytest
import yaml

from conftest import write_quotes
from longview.cli import main
from longview.config import ConfigError, load_config

BASE = {"AAA": 95.0, "BBB": 200.0, "CCC": 49.0, "ZZZ": 10.0}


def state(ws):
    return json.loads((ws / "state" / "mos-state.json").read_text())


def result(ws):
    return json.loads((ws / "o.json").read_text())


# ---------------------------------------------------------------- distance, flags, clocks
def test_distance_to_trip_and_near_flag(ws, run):
    q = write_quotes(ws, "q.json", BASE)
    code, out = run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    assert code == 0
    rows = result(ws)["rows"]
    assert rows["AAA"]["nearest"]["dist"] == pytest.approx(95 / 90 - 1)
    assert rows["AAA"]["flags"] == ["near"]
    assert rows["BBB"]["nearest"]["name"] == "starter"  # 190 is closer than 160
    assert "+5.6%" in out


def test_tripped_flag_and_candidate(ws, run):
    q = write_quotes(ws, "q.json", {**BASE, "AAA": 88.0})
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "- **AAA** starter ≤ $90 — spot $88.00 (spot ≤ level) · `trip 1/3`" in out
    assert "WORK THE ON-TRIP CHECKLIST" in out


def test_moved_and_quiet_flags(ws, run):
    run("render", "--quotes", write_quotes(ws, "q1.json", {**BASE, "CCC": 60.0}), "--date", "2026-03-02", "--commit")
    q2 = write_quotes(ws, "q2.json", {**BASE, "BBB": 210.0, "CCC": 60.0})  # BBB +5% vs last commit
    run("render", "--quotes", q2, "--date", "2026-03-03", "--json", str(ws / "o.json"))
    rows = result(ws)["rows"]
    assert rows["BBB"]["flags"] == ["moved"]
    assert rows["CCC"]["flags"] == ["quiet"]
    assert rows["AAA"]["flags"] == ["near"]


def test_clock_advance_same_day_idempotent_and_reset(ws, run):
    key = "AAA|starter"
    trip = write_quotes(ws, "t.json", {**BASE, "AAA": 88.0})
    ok = write_quotes(ws, "ok.json", BASE)
    run("render", "--quotes", trip, "--date", "2026-03-02", "--commit")
    assert state(ws)["clocks"][key]["count"] == 1
    run("render", "--quotes", trip, "--date", "2026-03-02", "--commit")
    assert state(ws)["clocks"][key]["count"] == 1
    run("render", "--quotes", trip, "--date", "2026-03-03", "--commit")
    assert state(ws)["clocks"][key]["count"] == 2
    _, out = run("render", "--quotes", ok, "--date", "2026-03-04", "--commit")
    assert state(ws)["clocks"][key]["count"] == 2  # cumulative, not consecutive
    assert "`trip 2/3` (starter, not today)" in out
    (ws / "levels.yaml").write_text((ws / "levels.yaml").read_text().replace("2026-01-01", "2026-03-05"))
    run("render", "--quotes", trip, "--date", "2026-03-06", "--commit")
    c = state(ws)["clocks"][key]
    assert c["count"] == 1 and c["count_since"] == "2026-03-05" and c["dates"] == ["2026-03-06"]


def test_at_three_message(ws, run):
    trip = write_quotes(ws, "t.json", {**BASE, "AAA": 88.0})
    for d in ("2026-03-02", "2026-03-03", "2026-03-04"):
        _, out = run("render", "--quotes", trip, "--date", d, "--commit")
    assert "AT 3: log the pass, reset the clock" in out


def dated(ws, name, prices, session):
    """A quotes file carrying its session date, as `quotes fetch` writes one."""
    p = Path(write_quotes(ws, name, prices))
    p.write_text(json.dumps({"date": session, "quotes": json.loads(p.read_text())}))
    return str(p)


def test_clocks_count_sessions_not_run_dates(ws, run):
    key = "AAA|starter"
    s1 = dated(ws, "s1.json", {**BASE, "AAA": 88.0}, "2026-03-02")
    for d in ("2026-03-02", "2026-03-03", "2026-03-04"):     # one session, seen on three run dates
        _, out = run("render", "--quotes", s1, "--date", d, "--commit")
    assert state(ws)["clocks"][key] == {"count": 1, "count_since": "2026-01-01", "dates": ["2026-03-02"]}
    assert "`trip 1/3`" in out and "AT 3" not in out and "clocks counted the 2026-03-02 session" in out
    run("render", "--quotes", dated(ws, "s2.json", {**BASE, "AAA": 88.0}, "2026-03-04"), "--date", "2026-03-05", "--commit")
    assert state(ws)["clocks"][key]["dates"] == ["2026-03-02", "2026-03-04"]
    assert state(ws)["sessions"]["2026-03-05"] == "2026-03-04"


def test_without_a_session_date_clocks_count_the_run_date(ws, run):
    from longview import tracker as T
    s1 = dated(ws, "s1.json", {**BASE, "AAA": 88.0}, "2026-03-02")
    run("render", "--quotes", s1, "--date", "2026-03-02", "--commit")
    _, out = run("render", "--quotes", s1, "--quote", "AAA=87", "--date", "2026-03-03", "--commit")
    assert state(ws)["clocks"]["AAA|starter"]["dates"] == ["2026-03-02", "2026-03-03"]
    assert "the quotes carry no session date, so clocks counted the run date" in out
    assert "2026-03-03" not in state(ws)["sessions"]
    other = dated(ws, "s3.json", BASE, "2026-03-03")
    assert T.quotes_session([s1, other]) is None and T.quotes_session([s1, s1]) == "2026-03-02"
    assert T.quotes_session([write_quotes(ws, "plain.json", BASE)]) is None


def test_a_session_before_the_clock_reset_does_not_count(ws, run):
    (ws / "levels.yaml").write_text((ws / "levels.yaml").read_text().replace("2026-01-01", "2026-03-03"))
    run("render", "--quotes", dated(ws, "s.json", {**BASE, "AAA": 88.0}, "2026-03-02"), "--date", "2026-03-04", "--commit")
    assert state(ws)["clocks"]["AAA|starter"] == {"count": 0, "count_since": "2026-03-03", "dates": []}


def test_a_state_file_from_before_sessions_is_re_dated_from_the_saved_tracker_output(ws, run):
    key = "AAA|starter"
    (ws / "state" / "tracker").mkdir(parents=True)
    # a morning run on 03-03 read the 03-02 session, and its saved tracker output says so
    (ws / "state/tracker/tracker-2026-03-03.json").write_text(json.dumps({"date": "2026-03-03", "session": "2026-03-02"}))
    legacy = {"last_commit": "2026-03-03", "fx": {}, "runs": {"2026-03-03": {}},
              "clocks": {key: {"count": 1, "count_since": "2026-01-01", "dates": ["2026-03-03"]},
                         "BBB|starter": {"count": 1, "count_since": None, "dates": ["2026-02-27"]}}}
    (ws / "state/mos-state.json").write_text(json.dumps(legacy))
    _, out = run("clock")
    assert "AAA|starter: trip 1/3 since 2026-01-01 · counted ['2026-03-02']" in out
    assert "BBB|starter: trip 1/3 since None · counted ['2026-02-27']" in out   # no saved session: unchanged
    trip = {**BASE, "AAA": 88.0}
    run("render", "--quotes", dated(ws, "a.json", trip, "2026-03-03"), "--date", "2026-03-04", "--commit")
    assert state(ws)["clocks"][key] == {"count": 2, "count_since": "2026-01-01", "dates": ["2026-03-02", "2026-03-03"]}
    run("render", "--quotes", dated(ws, "b.json", trip, "2026-03-03"), "--date", "2026-03-05", "--commit")
    assert state(ws)["clocks"][key]["count"] == 2
    assert state(ws)["sessions"] == {"2026-03-03": "2026-03-02", "2026-03-04": "2026-03-03", "2026-03-05": "2026-03-03"}


# ---------------------------------------------------------------- unified sleeve model, sizing
def test_every_sleeve_gets_the_same_tables(ws, run):
    q = write_quotes(ws, "q.json", BASE)
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    for label in ("core acct", "side acct"):
        assert f"#### Distance-to-trip — {label}" in out
        assert f"Sleeve {label}: positions" in out
    assert out.count("| Held | Weight |") == 2
    assert out.count("Adds available:") == 1  # only the sleeve with add_size


def test_weights_and_headroom_use_total_including_cash(ws, run):
    q = write_quotes(ws, "q.json", BASE)
    run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    sz = result(ws)["sizing"]["core"]
    total = 95 + 600 + 1000 + 50  # AAA + BBB + ZZZ + cash
    assert sz["sleeve"] == {"invested": 1695, "cash": 50.0, "total": total}
    aaa = sz["weights"]["AAA"]
    assert aaa["weight"] == pytest.approx(95 / total)
    assert aaa["headroom_normal"] == pytest.approx(0.08 * total - 95)
    assert aaa["headroom_hard"] == pytest.approx(0.10 * total - 95)
    bbb = sz["weights"]["BBB"]  # 600/1745 = 34% > 25% hard
    assert bbb["headroom_normal"] == 0.0 and bbb["over_hard"] is True


def test_sleeve_ceiling_override(ws, run):
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    cfg["sleeves"]["core"]["ceilings"] = {"Deep": {"normal": 0.5, "hard": 0.6}}
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg))
    q = write_quotes(ws, "q.json", BASE)
    run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    w = result(ws)["sizing"]["core"]["weights"]["AAA"]
    assert (w["ceiling_normal"], w["ceiling_hard"]) == (0.5, 0.6)


def test_add_math_and_adds_available(ws, run):
    q = write_quotes(ws, "q.json", BASE)  # CCC 49 is -2% vs fair 50: inside Growth's add zone
    _, out = run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    s = result(ws)["sizing"]["side"]["adds"]["CCC"]
    assert s["shares"] == 21 and s["cost"] == pytest.approx(1029)  # ceil(1000/49)
    assert s["over_cap"] is False  # 980 + 1029 <= 4000
    assert s["cash_left"] == pytest.approx(5000 - 1029)
    assert "**[side acct] CCC** inside add zone vs fair — 21 sh" in out
    assert "Adds available: 5 × $1k (cash $5,000 · cash floor $1k)" in out


def test_add_zone_is_per_bucket(ws, run):
    # Deep has no add_zone_vs_fair, so an untripped name below fair is not an add candidate
    (ws / "levels.yaml").write_text((ws / "levels.yaml").read_text().replace("bucket: Growth\n    sleeves: [side]", "bucket: Deep\n    sleeves: [side]"))
    q = write_quotes(ws, "q.json", BASE)
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "**[side acct] CCC**" not in out


def test_no_add_suppresses_add_candidate(ws, run):
    (ws / "levels.yaml").write_text((ws / "levels.yaml").read_text().replace("    fair: 50\n", "    fair: 50\n    no_add: [side]\n"))
    q = write_quotes(ws, "q.json", BASE)
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "**[side acct] CCC**" not in out and "adds closed by a logged decision" in out


def test_markers_print_per_sleeve(ws, run):
    (ws / "levels.yaml").write_text((ws / "levels.yaml").read_text().replace(
        "    fair: 200\n", "    fair: 200\n    markers:\n      - {name: review, level: 220}\n"))
    q = write_quotes(ws, "q.json", BASE)
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert out.count("Markers (informational, never trip): BBB review") == 1  # BBB is only in core


def test_works_without_positions(ws, run):
    (ws / "holdings.yaml").unlink()
    q = write_quotes(ws, "q.json", BASE)
    code, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert code == 0
    assert "no positions supplied, so no add math" in out
    assert "Sleeve core acct" not in out and "#### Distance-to-trip — core acct" in out


# ---------------------------------------------------------------- alerts: render, tier match, watch
def test_render_shows_every_logged_trip_since_last_run_however_old(ws, run):
    q = write_quotes(ws, "q.json", BASE)
    run("render", "--quotes", q, "--date", "2026-03-02", "--commit")
    (ws / "alerts-log.md").write_text("- 2026-03-02 — AAA $88.00 reached ≤90 trip (Deep / ENTRY · starter)\n")
    _, out = run("render", "--quotes", q, "--date", "2026-03-20")  # 18 days later
    assert "Alerts-log entries since the last brief:" in out
    assert "2026-03-02 — AAA $88.00 reached ≤90 trip" in out


def test_logged_trip_belongs_to_exactly_its_tier(ws, run):
    (ws / "alerts-log.md").write_text("- 2026-03-01 — BBB $150.00 reached ≤160 trip (Growth / ADD · fat pitch)\n")
    q = write_quotes(ws, "q.json", BASE)  # BBB at 200: neither tier tripped by spot
    run("render", "--quotes", q, "--date", "2026-02-28", "--commit")
    run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    tiers = {t["name"]: t for t in result(ws)["rows"]["BBB"]["tiers"]}
    assert tiers["fat pitch"]["logged_trip"] is True
    assert tiers["starter"]["logged_trip"] is False and tiers["starter"]["clock_after"] == 0


def test_alerts_log_trip_counts_in_render(ws, run):
    (ws / "alerts-log.md").write_text("- 2026-03-01 — AAA $88.00 reached ≤90 trip (Deep / ENTRY · starter)\n")
    q = write_quotes(ws, "q.json", BASE)
    run("render", "--quotes", q, "--date", "2026-02-28", "--commit")
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "alerts-log trip since last brief" in out


def test_first_run_with_no_baseline_does_not_replay_the_log(ws, run):
    q = write_quotes(ws, "q.json", BASE)
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "alerts-log trip since last brief" not in out and "no entries since the log began" in out


def test_watch_dry_run_and_append_only_one_line_per_tripped_tier(ws, run):
    q = write_quotes(ws, "q.json", {**BASE, "AAA": 88.0, "BBB": 150.0})  # BBB trips both tiers
    before = (ws / "alerts-log.md").read_text()
    _, out = run("watch", "--quotes", q, "--date", "2026-03-02")
    assert "dry run — would append" in out and (ws / "alerts-log.md").read_text() == before
    run("watch", "--quotes", q, "--date", "2026-03-02", "--append-alerts")
    log = (ws / "alerts-log.md").read_text()
    assert log.startswith(before)
    assert log[len(before):].splitlines() == [
        "- 2026-03-02 — AAA $88.00 reached ≤90 trip (Deep / ENTRY · starter)",
        "- 2026-03-02 — BBB $150.00 reached ≤190 trip (Growth / ADD · starter)",
        "- 2026-03-02 — BBB $150.00 reached ≤160 trip (Growth / ADD · fat pitch)"]
    _, out = run("watch", "--quotes", q, "--date", "2026-03-02", "--append-alerts")
    assert (ws / "alerts-log.md").read_text() == log and "not re-appended" in out


def test_watch_guard_checks_every_tier_not_just_the_deepest(ws, run):
    (ws / "alerts-log.md").write_text("- 2026-03-02 — BBB $150.00 reached ≤160 trip (Growth / ADD · fat pitch)\n")
    q = write_quotes(ws, "q.json", {**BASE, "BBB": 150.0})
    run("watch", "--quotes", q, "--date", "2026-03-02", "--append-alerts")
    lines = (ws / "alerts-log.md").read_text().splitlines()
    assert len(lines) == 2 and lines[1].endswith("(Growth / ADD · starter)")


def test_watch_message_uses_bucket_text(ws, run):
    q = write_quotes(ws, "q.json", {**BASE, "AAA": 88.0, "BBB": 150.0})
    _, out = run("watch", "--quotes", q, "--date", "2026-03-02")
    assert "Real discount." in out and "Scale-in candidate." in out


def test_append_adds_missing_newline(ws, run):
    (ws / "alerts-log.md").write_text("- 2026-01-02 — AAA $89.00 reached ≤90 trip (x)")
    q = write_quotes(ws, "q.json", {**BASE, "AAA": 88.0})
    run("watch", "--quotes", q, "--date", "2026-03-02", "--append-alerts")
    lines = (ws / "alerts-log.md").read_text().splitlines()
    assert len(lines) == 2 and lines[0].endswith("(x)")


# ---------------------------------------------------------------- check
def test_check_ok_and_mismatch(ws, run):
    code, out = run("check")
    assert code == 0 and "agree" in out
    (ws / "prose.md").write_text((ws / "prose.md").read_text().replace("Starter at $90", "Starter at $95"))
    code, out = run("check")
    assert code == 1 and "AAA: tier 'starter' level $90 not found" in out
    (ws / "prose.md").write_text((ws / "prose.md").read_text().replace("## Changelog", "### DDD — Delta\nACTIVE\n\n## Changelog"))
    _, out = run("check")
    assert "DDD: in prose.md Active but missing from levels.yaml" in out


def test_check_status_is_a_whole_word(ws, run):
    (ws / "prose.md").write_text((ws / "prose.md").read_text().replace("ACTIVE. Starter", "INACTIVE. Starter"))
    code, out = run("check")
    assert code == 1 and "AAA: YAML says active but the section does not say ACTIVE" in out


def test_check_runs_on_render(ws, run):
    (ws / "prose.md").write_text((ws / "prose.md").read_text().replace("$160", "$150"))
    q = write_quotes(ws, "q.json", BASE)
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "Tracker warnings" in out and "BBB: tier 'fat pitch' level $160" in out


# ---------------------------------------------------------------- config errors
def test_unknown_bucket_is_a_config_error(ws, capsys):
    (ws / "levels.yaml").write_text((ws / "levels.yaml").read_text().replace("bucket: Growth\n    sleeves: [core]", "bucket: Mystery\n    sleeves: [core]"))
    assert main(["tracker", "--workspace", str(ws), "symbols"]) == 2
    err = capsys.readouterr().err
    assert "BBB: bucket 'Mystery' is not defined under `buckets:`" in err and "Growth, Deep" in err


def test_account_mapped_to_two_sleeves_is_an_error(ws):
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    cfg["sleeves"]["side"]["broker_accounts"].append("A1")
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg))
    with pytest.raises(ConfigError, match="'A1' is mapped to two sleeves"):
        load_config(ws)


def test_cash_floor_needs_add_size(ws):
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    del cfg["sleeves"]["side"]["add_size"]
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg))
    with pytest.raises(ConfigError, match="need add_size"):
        load_config(ws)


def test_example_preset_loads(tmp_path):
    shutil.copy(Path(__file__).parent.parent / "presets/quality-mos/longview.example.yaml", tmp_path / "longview.yaml")
    cfg = load_config(tmp_path)
    assert set(cfg.buckets) == {"Compounder", "Value"} and "main" in cfg.sleeves


# ---------------------------------------------------------------- broker adapter
def _broker(ws):
    pos = {"accounts": [
        {"account": "A1", "positions": [
            {"symbol": "AAA", "quantity": 10, "market_value": 950, "average_price": 80, "day_pnl": 5, "open_pnl": 100},
            {"symbol": "ETFX", "quantity": 1, "market_value": 500},
            {"symbol": "FUNDX", "quantity": 1, "market_value": 200},
            {"symbol": "MMF", "quantity": 1, "market_value": 40}]},
        {"account": "A2", "positions": [
            {"symbol": "AAA", "quantity": 10, "market_value": 950, "average_price": 100, "day_pnl": 1, "open_pnl": -50},
            {"symbol": "MMF", "quantity": 1, "market_value": 10}]},
        {"account": "B2", "positions": [
            {"symbol": "CCC", "quantity": 20, "market_value": 980, "average_price": 40},
            {"symbol": "MMF", "quantity": 1, "market_value": 3000}]},
        {"account": "A1x", "positions": [{"symbol": "AAA", "market_value": 1}]},
        {"account": "Z9", "positions": []}]}
    (ws / "p.json").write_text(json.dumps(pos))
    return str(ws / "p.json")


def test_broker_adapter_merges_accounts_counts_funds_and_warns(ws, run):
    q = write_quotes(ws, "q.json", BASE)
    _, out = run("render", "--quotes", q, "--positions", _broker(ws), "--date", "2026-03-02", "--json", str(ws / "o.json"))
    sz = result(ws)["sizing"]
    core = sz["core"]
    assert core["sleeve"] == {"invested": 950 + 500 + 200 + 950, "cash": 50.0, "total": 2650.0}  # ETF and fund counted
    aaa = core["weights"]["AAA"]
    assert aaa["qty"] == 20 and aaa["mv"] == 1900 and aaa["avg"] == pytest.approx(90)
    assert aaa["day_pnl"] == 6 and aaa["open_pnl"] == 50
    assert sz["side"]["sleeve"]["cash"] == 3000.0
    assert "not mapped to any sleeve (ignored): A1x, Z9" in out  # exact match only; 'A1x' is not 'A1'


def test_native_holdings_count_everything_but_cash_equivalents(ws, run):
    (ws / "holdings.yaml").write_text("sleeves:\n  core:\n    - {symbol: ETFY, shares: 10, cost_basis: 5}\n    - {symbol: MMF, shares: 100}\n")
    q = write_quotes(ws, "q.json", {**BASE, "ETFY": 20.0})
    run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    assert result(ws)["sizing"]["core"]["sleeve"] == {"invested": 200.0, "cash": 100.0, "total": 300.0}


def test_symbols_and_clock(ws, run):
    _, out = run("symbols")
    assert out.startswith("symbols to quote: AAA, BBB, CCC")
    q = write_quotes(ws, "q.json", {**BASE, "AAA": 88.0})
    run("render", "--quotes", q, "--date", "2026-03-02", "--commit")
    _, out = run("clock", "AAA|starter", "--set", "2", "--since", "2026-03-01")
    assert "AAA|starter: trip 2/3 since 2026-03-01" in out


def test_check_config_accepts_hyphenated_tickers(ws):
    levels = (ws / "levels.yaml").read_text()
    (ws / "levels.yaml").write_text(levels.replace("  BBB:", "  BRK-B:", 1))
    (ws / "prose.md").write_text((ws / "prose.md").read_text().replace("### BBB", "### BRK-B"))
    from longview.tracker import Workspace, check_config
    from longview.config import load_config
    w = Workspace(load_config(ws))
    assert not [p for p in check_config(w, w.load_levels()) if "BRK-B" in p]


# ---------------------------------------------------------------- pending names, empty sleeves
def _empty_tables(out):
    """Header rows of Markdown tables that no data row follows."""
    lines = out.splitlines()
    return [lines[i - 1] for i, ln in enumerate(lines)
            if ln.startswith("|---") and (i + 1 >= len(lines) or not lines[i + 1].startswith("|"))]


def _pend_ddd(ws):
    lv = yaml.safe_load((ws / "levels.yaml").read_text())
    lv["names"]["DDD"] = {"name": "Delta", "type": "ADD", "bucket": "Deep", "sleeves": ["core"], "status": "pending"}
    (ws / "levels.yaml").write_text(yaml.safe_dump(lv, sort_keys=False))
    (ws / "holdings.yaml").write_text(
        (ws / "holdings.yaml").read_text().replace("    - {symbol: MMF, shares: 50}\n",
                                                   "    - {symbol: DDD, shares: 10, cost_basis: 20}\n    - {symbol: MMF, shares: 50}\n", 1))


def test_held_pending_name_is_sized_but_not_tracked(ws, run):
    _pend_ddd(ws)
    q = write_quotes(ws, "q.json", {**BASE, "DDD": 25})
    _, out = run("render", "--quotes", q, "--date", "2026-03-02", "--json", str(ws / "o.json"))
    res = result(ws)
    w = res["sizing"]["core"]["weights"]["DDD"]
    assert (w["ceiling_normal"], w["ceiling_hard"]) == (0.08, 0.10)
    assert w["weight"] == pytest.approx(250 / (95 + 600 + 1000 + 250 + 50))
    assert w["over_hard"] is True
    assert "DDD" not in res["rows"]
    held = out.split("| Held |")[1].split("#### ")[0]
    assert "| DDD |" in held and "over hard ceiling" in held
    assert "**DDD**" not in out and "DDD" not in out.split("#### Distance-to-trip")[1].split("| Held |")[0]


def test_empty_sleeve_prints_one_line_and_no_empty_tables(ws, run):
    lv = yaml.safe_load((ws / "levels.yaml").read_text())
    lv["names"]["CCC"]["sleeves"] = lv["names"]["AAA"]["sleeves"] = ["core"]
    (ws / "levels.yaml").write_text(yaml.safe_dump(lv, sort_keys=False))
    (ws / "holdings.yaml").write_text(
        "sleeves:\n  core:\n    - {symbol: AAA, shares: 1, cost_basis: 80}\n    - {symbol: CCC, shares: 2, cost_basis: 40}\n"
        "  side:\n    - {symbol: IDX, shares: 10, cost_basis: 5, role: core}\n")
    q = write_quotes(ws, "q.json", {**BASE, "IDX": 6})
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    assert "Sleeve side acct: positions $60 (all core), cash $0\n" in out
    assert "Distance-to-trip — side acct" not in out
    assert "any add needs a sale" not in out.split("Sleeve side acct")[1].split("####")[0]
    assert out.count("Ceiling base") == 1
    assert _empty_tables(out) == []


def test_sleeve_with_only_watch_names_keeps_trip_table_without_sizing_table(ws, run):
    (ws / "holdings.yaml").write_text(
        "sleeves:\n  core:\n    - {symbol: AAA, shares: 1, cost_basis: 80}\n  side:\n    - {symbol: IDX, shares: 10, cost_basis: 5, role: core}\n")
    q = write_quotes(ws, "q.json", {**BASE, "IDX": 6})
    _, out = run("render", "--quotes", q, "--date", "2026-03-02")
    side = out.split("#### Distance-to-trip — side acct")[1].split("####")[0]
    assert "**CCC**" in side and "Sleeve side acct: positions $60" in side and "| Held |" not in side
    assert _empty_tables(out) == []
