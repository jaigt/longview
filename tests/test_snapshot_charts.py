import copy
import json
import xml.etree.ElementTree as ET

import pytest

from conftest import write_quotes
from longview import charts as C
from longview import snapshot as SN
from longview.cli import main

D1, D2 = "2026-03-02", "2026-03-03"
CALM = {"AAA": 105, "BBB": 230, "CCC": 60}


@pytest.fixture
def snap(ws, capsys):
    def _snap(date, prices, *extra, prev=None):
        q = write_quotes(ws, f"q-{date}.json", prices, prev)
        code = main(["snapshot", "--workspace", str(ws), "--quotes", q, "--date", date, *extra])
        capsys.readouterr()
        assert code == 0
        return json.loads((ws / "state" / "snapshots" / f"{date}.json").read_text())
    return _snap


def test_snapshot_writes_no_tracker_state(ws, snap):
    s = snap(D1, {"AAA": 80, "BBB": 150, "CCC": 40})  # every tier tripped
    assert not (ws / "state" / "mos-state.json").exists()
    assert not (ws / "alerts-log.md").read_text().count(D1)
    assert sorted(p.name for p in (ws / "state").iterdir()) == ["snapshots"]
    assert s["names"]["AAA"]["tiers"][0]["tripped"] is True


def test_snapshot_leaves_existing_state_untouched(ws, snap, capsys):
    q = write_quotes(ws, "q.json", CALM)
    assert main(["tracker", "--workspace", str(ws), "render", "--quotes", q, "--date", D1, "--commit"]) == 0
    capsys.readouterr()
    before = (ws / "state" / "mos-state.json").read_bytes()
    snap(D2, {"AAA": 80, "BBB": 150, "CCC": 40})
    assert (ws / "state" / "mos-state.json").read_bytes() == before


def test_snapshot_rerun_overwrites_that_day(ws, snap):
    snap(D1, CALM)
    s = snap(D1, {**CALM, "AAA": 99})
    assert s["names"]["AAA"]["spot"] == 99
    assert [p.name for p in (ws / "state" / "snapshots").iterdir()] == [f"{D1}.json"]


def test_snapshot_content(snap):
    s = snap(D1, CALM)
    assert s["schema"] == 1 and s["date"] == D1
    aaa = s["names"]["AAA"]
    assert aaa["held"] and aaa["shares"] == 1
    assert s["names"]["BBB"]["tiers"][0]["level"] == 190  # tiers sorted high to low
    assert s["holdings"]["ZZZ"]["role"] == "active"
    assert set(s["portfolios"]["default"]["active"]) >= {"AAA", "BBB", "CCC"}
    assert s["thresholds"] == {"proximity_band": 0.1, "move_flag": 0.03}


def test_diff_identical_is_empty(ws, snap, capsys):
    snap(D1, CALM)
    snap(D2, CALM)
    assert main(["snapshot", "diff", "--workspace", str(ws), "--date", D2, "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["empty"] and d["against"] == D1
    main(["snapshot", "diff", "--workspace", str(ws), "--date", D2])
    assert "No changes." in capsys.readouterr().out


def test_diff_without_previous(ws, snap, capsys):
    snap(D1, CALM)
    assert main(["snapshot", "diff", "--workspace", str(ws), "--date", D1]) == 0
    assert "no earlier snapshot" in capsys.readouterr().out


def test_diff_detects_trips_band_moves(ws, snap, capsys):
    snap(D1, CALM)
    # AAA through 90, BBB into the band above 190 (190 * 1.1 = 209), CCC +20%
    snap(D2, {"AAA": 85, "BBB": 200, "CCC": 72})
    main(["snapshot", "diff", "--workspace", str(ws), "--date", D2, "--json"])
    c = json.loads(capsys.readouterr().out)["categories"]
    assert [(e["symbol"], e["tier"], e["change"]) for e in c["trips"]] == [("AAA", "starter", "tripped")]
    assert [(e["symbol"], e["change"]) for e in c["band"]] == [("BBB", "entered")]
    assert [e["symbol"] for e in c["moves"]] == ["CCC", "AAA", "BBB"][: len(c["moves"])]
    assert {e["symbol"] for e in c["moves"]} == {"AAA", "BBB", "CCC"}
    # and back out again
    snap("2026-03-04", CALM)
    main(["snapshot", "diff", "--workspace", str(ws), "--date", "2026-03-04", "--json"])
    c = json.loads(capsys.readouterr().out)["categories"]
    assert [(e["symbol"], e["change"]) for e in c["trips"]] == [("AAA", "un-tripped")]
    assert [(e["symbol"], e["change"]) for e in c["band"]] == [("BBB", "left")]


def test_diff_explicit_against(ws, snap, capsys):
    snap(D1, CALM)
    snap(D2, CALM)
    snap("2026-03-04", {**CALM, "CCC": 80})
    main(["snapshot", "diff", "--workspace", str(ws), "--date", "2026-03-04", "--against", D1, "--json"])
    d = json.loads(capsys.readouterr().out)
    assert d["against"] == D1 and [m["symbol"] for m in d["categories"]["moves"]] == ["CCC"]


def test_diff_holdings_flags_mix_tracking():
    base = {"date": D1, "thresholds": {"move_flag": 0.03}, "names": {}, "holdings": {
        "AAA": {"shares": 10}, "OLD": {"shares": 5}, "SAME": {"shares": 1}},
        "portfolios": {"p": {"over_target": False, "active_share": .50, "core_share": .30, "cash_share": .20,
                             "active": {"AAA": {"concentrated": False, "sleeves": {
                                 "s": {"over_normal": False, "over_hard": False}}}}}}}
    new = copy.deepcopy(base)
    new.update(date=D2)
    new["holdings"] = {"AAA": {"shares": 12}, "NEW": {"shares": 3}, "SAME": {"shares": 1}}
    pf = new["portfolios"]["p"]
    pf.update(over_target=True, active_share=.52, core_share=.25, cash_share=.23)
    pf["active"]["AAA"]["concentrated"] = True
    pf["active"]["AAA"]["sleeves"]["s"].update(over_normal=True, over_hard=True)
    new["names"]["ZZZ"] = {"symbol": "ZZZ"}
    d = SN.diff(base, new)
    c = d["categories"]
    assert [(e["symbol"], e["change"]) for e in c["holdings"]] == [("AAA", "shares"), ("NEW", "new"), ("OLD", "closed")]
    assert [(e["flag"], e["change"]) for e in c["flags"]] == [
        ("over_target", "on"), ("concentrated", "on"), ("over_hard_ceiling:s", "on"), ("over_normal_ceiling:s", "on")]
    assert [e["kind"] for e in c["mix"]] == ["active", "core", "cash"]  # +2, -5, +3 points
    assert c["tracking"] == [{"symbol": "ZZZ", "change": "newly tracked"}]
    assert list(c) == list(SN.CATEGORIES)
    off = SN.diff(new, base)["categories"]
    assert all(e["change"] == "off" for e in off["flags"]) and len(off["flags"]) == 4


def test_diff_mix_threshold_is_one_point():
    mk = lambda a: {"date": "x", "thresholds": {"move_flag": .03}, "names": {}, "holdings": {}, "portfolios": {
        "p": {"over_target": False, "active_share": a, "core_share": .5, "cash_share": 1 - .5 - a, "active": {}}}}
    assert SN.diff(mk(.30), mk(.305))["empty"]
    assert not SN.diff(mk(.30), mk(.32))["empty"]


# ------------------------------------------------------------------ charts
def run_charts(ws, capsys, date, *extra):
    out = ws / "charts-out"
    assert main(["charts", "--workspace", str(ws), "--date", date, "--out", str(out), *extra]) == 0
    capsys.readouterr()
    return out


def test_charts_files_and_xml(ws, snap, capsys):
    snap(D1, CALM)
    snap(D2, {"AAA": 85, "BBB": 200, "CCC": 72}, prev=CALM)  # prev_close makes the day moves flag "moved"
    out = run_charts(ws, capsys, D2)
    assert sorted(p.name for p in out.iterdir()) == ["allocation.svg", "charts.html", "charts.md",
                                                    "since-last.svg", "trip-ladder.svg"]
    for p in out.glob("*.svg"):
        root = ET.parse(p).getroot()
        assert root.tag.endswith("svg")
    ET.fromstring(("<r>" + (out / "charts.html").read_text().split("<body>")[1].split("</body>")[0] + "</r>")
                  .replace("<details>", "<details>"))  # the page body is well-formed too
    ladder = (out / "trip-ladder.svg").read_text()
    for sym in ("AAA", "BBB", "CCC"):
        assert f">{sym}<" in ladder
    assert "TRIPPED" in ladder and "held" in ladder and "watch" in ladder
    assert "http" not in (out / "charts.html").read_text().replace("http://www.w3.org/2000/svg", "")
    assert "<script" not in (out / "charts.html").read_text()
    md = (out / "charts.md").read_text()
    assert "(trip-ladder.svg)" in md and "(allocation.svg)" in md and md.count("![") == 3


def test_charts_valuation_only_with_data(ws, snap, capsys):
    snap(D1, CALM)
    out = run_charts(ws, capsys, D1)
    assert not (out / "valuation.svg").exists() and "valuation" not in (out / "charts.md").read_text()
    hist = {"symbol": "AAA", "current": {"date": D1, "pe": 18.0},
            "windows": [{"window": "all", "min": 8.0, "p25": 12.0, "median": 15.0, "p75": 19.0, "max": 30.0,
                         "current_percentile": 70.0}]}
    f = ws / "aaa-history.json"
    f.write_text(json.dumps(hist))
    out = run_charts(ws, capsys, D1, "--valuation", str(f))
    svg = (out / "valuation.svg").read_text()
    ET.fromstring(svg)
    assert ">AAA<" in svg and "18.0x" in svg and "percentile 70" in svg and "min 8.0x" in svg
    assert "(valuation.svg)" in (out / "charts.md").read_text()
    # a result for a symbol that is not tracked, or one with an error, adds nothing
    f.write_text(json.dumps([{**hist, "symbol": "NOPE"}, {"symbol": "AAA", "error": "x"}]))
    out = run_charts(ws, capsys, D1, "--valuation", str(f))
    assert not (out / "valuation.svg").exists()


def test_charts_zero_positions_and_single_tier(ws, snap, capsys):
    (ws / "holdings.yaml").unlink()
    s = snap(D1, CALM)
    assert s["portfolios"] == {} and not any(n["held"] for n in s["names"].values())
    out = run_charts(ws, capsys, D1)
    assert not (out / "allocation.svg").exists()
    ladder = (out / "trip-ladder.svg").read_text()
    ET.fromstring(ladder)
    assert ladder.count(">watch<") == 3 and ">CCC<" in ladder  # CCC has one tier


def test_charts_theme_and_missing_snapshot(ws, snap, capsys):
    snap(D1, CALM)
    out = run_charts(ws, capsys, D1, "--theme", "dark")
    assert "prefers-color-scheme" not in (out / "trip-ladder.svg").read_text()
    out = run_charts(ws, capsys, D1)
    assert "prefers-color-scheme: dark" in (out / "trip-ladder.svg").read_text()
    assert main(["charts", "--workspace", str(ws), "--date", "2030-01-01"]) == 2


def test_ladder_order_puts_trips_first(snap):
    s = snap(D1, {"AAA": 85, "BBB": 200, "CCC": 60})
    assert [n["symbol"] for n in C.ladder_order(s["names"])][:2] == ["AAA", "BBB"]


def test_since_last_uses_stored_snapshots(ws, snap, capsys):
    snap(D1, CALM)
    snap(D2, {**CALM, "CCC": 72}, prev=CALM)
    svg = (run_charts(ws, capsys, D2) / "since-last.svg").read_text()
    ET.fromstring(svg)
    assert ">CCC<" in svg and "$72.00" in svg and "<polyline" in svg


def test_held_pending_name_is_in_snapshot_and_allocation_chart(ws, snap, capsys):
    import yaml
    lv = yaml.safe_load((ws / "levels.yaml").read_text())
    lv["names"]["DDD"] = {"name": "Delta", "type": "ADD", "bucket": "Deep", "sleeves": ["core"], "status": "pending"}
    (ws / "levels.yaml").write_text(yaml.safe_dump(lv, sort_keys=False))
    h = (ws / "holdings.yaml").read_text().replace("    - {symbol: MMF, shares: 50}\n",
                                                   "    - {symbol: DDD, shares: 10, cost_basis: 20}\n    - {symbol: MMF, shares: 50}\n", 1)
    (ws / "holdings.yaml").write_text(h)
    s = snap(D1, {**CALM, "DDD": 25})
    pf = next(iter(s["portfolios"].values()))
    sl = pf["active"]["DDD"]["sleeves"]["core"]
    assert sl["over_hard"] is True and sl["ceiling_hard"] == 0.10
    assert "DDD" not in s["names"]
    svg = (run_charts(ws, capsys, D1) / "allocation.svg").read_text()
    assert ">DDD" in svg and "OVER HARD" in svg
