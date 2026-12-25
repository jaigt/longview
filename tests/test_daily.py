"""`longview daily`: the model-free run, its stages, re-runs, the dry run, failures and the brief it writes."""
import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest
import yaml

from conftest import FakeProvider
from longview.cli import main
from longview.data import market as M
from longview.scaffold import init_workspace

D1, D2 = "2026-03-02", "2026-03-03"   # a Monday and a Tuesday
LEVELS = """\
version: 1
proximity_band_pct: 10
move_flag_pct: 3
names:
  AAA:
    name: Alpha Co
    type: ADD
    bucket: Compounder
    fair: 100
    fair_label: "~$100"
    tiers:
      - {name: starter, level: 95}
      - {name: fat pitch, level: 80}
  BBB:
    name: Beta Co
    type: ENTRY
    bucket: Value
    fair: 50
    fair_label: "~$50"
    tiers:
      - {name: starter, level: 40}
  CCC:
    name: Gamma Co
    type: ENTRY
    bucket: Compounder
    fair: 200
    fair_label: "~$200"
    tiers:
      - {name: starter, level: 180}
"""
PROSE = """\
### AAA — Alpha Co
- **Status:** ACTIVE · starter ≤ $95 · fat pitch ≤ $80 · fair ~$100

### BBB — Beta Co
- **Status:** ACTIVE · starter ≤ $40 · fair ~$50

### CCC — Gamma Co
- **Status:** ACTIVE · starter ≤ $180 · fair ~$200

## Pending"""
HOLDINGS = """\
sleeves:
  main:
    - {symbol: AAA, shares: 10, cost_basis: 70}
    - {symbol: IDX, shares: 20, role: core}
    - {symbol: MMF, shares: 1500}
"""
# closes by date; the last two dates are the sessions the two runs see
CLOSES = {
    "AAA": [104.0, 103.0, 104.0, 94.0],      # trips the $95 starter on D2
    "BBB": [45.0, 45.0, 44.0, 43.0],
    "CCC": [230.0, 231.0, 230.0, 231.0],
    "IDX": [199.0, 199.5, 200.0, 201.0],
    "SPY": [590.0, 591.0, 593.12, 590.75],
    "QQQ": [500.0, 501.0, 502.0, 499.0],
    "IWM": [220.0, 221.0, 222.0, 220.5],
    "^VIX": [15.0, 15.5, 16.2, 17.4],
    "^TNX": [4.10, 4.12, 4.15, 4.11],
}
DATES = ["2026-02-26", "2026-02-27", D1, D2]


def bars_until(last: str):
    return {s: [(d, c, True) for d, c in zip(DATES, v) if d <= last] for s, v in CLOSES.items()}


@pytest.fixture
def daily_ws(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    init_workspace(ws)
    (ws / "context/levels.yaml").write_text(LEVELS)
    wc = ws / "context/watch-config.md"
    wc.write_text(wc.read_text().replace("## Pending", PROSE, 1))
    (ws / "holdings.yaml").write_text(HOLDINGS)
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    cfg["data"] = {"price_provider": "fake"}
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    monkeypatch.delenv("LONGVIEW_SEC_CONTACT", raising=False)
    from longview.data import prices
    box = {"p": FakeProvider(bars=bars_until(D2))}
    monkeypatch.setitem(prices.PROVIDERS, "fake", lambda: box["p"])
    return ws, box


@pytest.fixture
def lv(capsys):
    def _run(*args):
        code = main(list(args))
        cap = capsys.readouterr()
        return code, cap.out + cap.err
    return _run


def daily(lv, ws, date, *extra):
    return lv("daily", "--workspace", str(ws), "--date", date, *extra)


def validate_brief(lv, ws, date):
    return lv("validate", "--workspace", str(ws), "--brief", str(ws / "briefs" / f"brief-{date}.md"))


def problems(out):
    return [l.split(": ", 2)[1] for l in out.splitlines() if ": brief." in l or ": placeholder" in l]


def runs(ws, dry=False):
    p = ws / "state" / ("dry-run" if dry else "") / "runs.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines()]


def state(ws):
    return json.loads((ws / "state" / "mos-state.json").read_text())


def tree(ws):
    """{relative path: sha256} for every file outside state/dry-run."""
    return {str(p.relative_to(ws)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(ws.rglob("*")) if p.is_file() and "dry-run" not in p.relative_to(ws).parts}


def fill_read(ws, date, read):
    p = ws / "briefs" / f"brief-{date}.md"
    text = p.read_text()
    start = text.index("<!-- /longview:generated -->") + len("<!-- /longview:generated -->")
    end = text.index("\n---\n\n## Working record")
    p.write_text(text[:start] + "\n\n" + read.strip() + "\n" + text[end:])
    return p


# ---------------------------------------------------------------- the full run
def test_full_run_writes_every_output_and_a_brief_whose_working_record_validates(daily_ws, lv):
    ws, box = daily_ws
    box["p"] = FakeProvider(bars=bars_until(D1))
    assert daily(lv, ws, D1)[0] == 0
    box["p"] = FakeProvider(bars=bars_until(D2))
    code, out = daily(lv, ws, D2)
    assert code == 0, out
    for rel in (f"state/quotes/quotes-{D2}.json", f"state/tracker/tracker-{D2}.json", f"state/tracker/tracker-{D2}.md",
                f"state/tracker/diff-{D2}.json", f"state/snapshots/{D2}.json", f"state/charts/{D2}/trip-ladder.svg",
                f"state/charts/{D2}/allocation.svg", f"state/charts/{D2}/charts.html", f"briefs/brief-{D2}.md"):
        assert (ws / rel).is_file(), rel
    brief = (ws / "briefs" / f"brief-{D2}.md").read_text()
    fm = yaml.safe_load(brief.split("---\n")[1])
    assert fm["day"] == "signal" and fm["model_free"] is False and fm["failed_stages"] == []
    head = brief.split("## Your calls today")[0]
    # the model-free picture opens the file: charts, what changed, the market
    assert f"](../state/charts/{D2}/trip-ladder.svg)" in head and f"](../state/charts/{D2}/allocation.svg)" in head
    assert "**AAA** starter (≤ $95) tripped at $94.00" in head
    assert "**Market:** S&P 500 (SPY) $590.75 (-0.4%)" in head and "10-year Treasury yield 4.11% (-0.04 pts)" in head
    record = brief.split("## Working record")[1]
    assert "#### Distance-to-trip" in record and "Filings:** skipped: no SEC contact configured" in record
    # only the read's placeholders fail: every number in the generated block is sourced
    code, out = validate_brief(lv, ws, D2)
    assert code == 1
    assert sorted(set(problems(out))) == ["brief.placeholder"], out
    line = runs(ws)[-1]
    assert line["date"] == D2 and line["exit"] == 0 and line["output"] == f"briefs/brief-{D2}.md"
    assert line["stages"]["quotes"] == "ok" and line["stages"]["filings"].startswith("skipped: no SEC contact")
    ev = [json.loads(l) for l in (ws / "state/evidence.jsonl").read_text().splitlines()]
    assert {e["symbol"] for e in ev if e["field"] == "day_change"} == set(M.DEFAULT)


def test_snapshot_command_builds_from_the_saved_tracker_output(daily_ws, lv):
    ws, _ = daily_ws
    assert daily(lv, ws, D2)[0] == 0
    p = ws / "state" / "snapshots" / f"{D2}.json"
    written = p.read_text()
    p.unlink()
    code, out = lv("snapshot", "--workspace", str(ws), "--date", D2)
    assert code == 0 and "from the saved tracker output" in out
    assert json.loads(p.read_text()) == json.loads(written)


# ---------------------------------------------------------------- commit once
def test_same_date_rerun_does_not_advance_clocks_twice_and_keeps_the_read(daily_ws, lv):
    ws, _ = daily_ws
    assert daily(lv, ws, D2)[0] == 0
    first = state(ws)
    assert first["clocks"]["AAA|starter"]["count"] == 1
    fill_read(ws, D2, "## Your calls today\n\n**No calls today.**\n\n## What moved\n\nAAA closed at $94.00.\n")
    code, out = daily(lv, ws, D2)
    assert code == 0 and "already committed: clocks not advanced again" in out
    assert state(ws) == first
    brief = (ws / "briefs" / f"brief-{D2}.md").read_text()
    assert "AAA closed at $94.00." in brief and "READ PENDING" not in brief
    assert brief.count("<!-- longview:generated") == 1 and brief.count("## Working record") == 1
    assert validate_brief(lv, ws, D2)[0] == 0
    assert [r["date"] for r in runs(ws)] == [D2, D2]


def test_an_earlier_date_cannot_rewind_a_later_commit(daily_ws, lv):
    ws, _ = daily_ws
    assert daily(lv, ws, D2)[0] == 0
    before = state(ws)
    code, out = daily(lv, ws, D1)
    assert code == 1 and "FAILED at tracker" in out and "already committed" in out
    assert state(ws) == before
    assert runs(ws)[-1]["stages"]["tracker"].startswith("failed:")


def test_no_commit_changes_no_state(daily_ws, lv):
    ws, box = daily_ws
    box["p"] = FakeProvider(bars=bars_until(D1))
    assert daily(lv, ws, D1)[0] == 0
    before = tree(ws)
    box["p"] = FakeProvider(bars=bars_until(D2))
    code, out = daily(lv, ws, D2, "--no-commit")
    assert code == 0, out
    assert tree(ws) == before
    dry = ws / "state" / "dry-run" / D2
    assert (dry / f"brief-{D2}.md").is_file() and (dry / "tracker" / f"tracker-{D2}.json").is_file()
    assert (dry / "evidence.jsonl").is_file() and (dry / "snapshots" / f"{D2}.json").is_file()
    assert "dry run: nothing committed" in (dry / f"brief-{D2}.md").read_text()
    assert "](charts/trip-ladder.svg)" in (dry / f"brief-{D2}.md").read_text()
    assert runs(ws, dry=True)[-1]["mode"] == "dry-run"


# ---------------------------------------------------------------- failures
def test_a_failed_critical_stage_stops_the_run_and_writes_no_brief(daily_ws, lv):
    ws, box = daily_ws
    box["p"] = FakeProvider(bars=bars_until(D2), errors={"BBB": "upstream timeout"})
    code, out = daily(lv, ws, D2)
    assert code == 1 and "FAILED at quotes" in out and "BBB" in out
    assert not (ws / "briefs" / f"brief-{D2}.md").exists()
    assert not (ws / "state" / "mos-state.json").exists()
    line = runs(ws)[-1]
    assert line["exit"] == 1 and line["output"] is None
    assert line["stages"]["quotes"].startswith("failed: no close for BBB")
    assert line["stages"]["tracker"].startswith("not run") and line["stages"]["brief"].startswith("not run")


def test_a_failed_other_stage_is_named_in_the_brief_and_fails_validation(daily_ws, lv):
    ws, box = daily_ws
    box["p"] = FakeProvider(bars=bars_until(D2), errors={"^VIX": "no data"})
    code, out = daily(lv, ws, D2, "--model-free")
    assert code == 1 and "FAILED at market" in out
    brief = (ws / "briefs" / f"brief-{D2}.md").read_text()
    assert "failed_stages:\n- market" in brief and "`market` failed: ^VIX" in brief
    code, out = validate_brief(lv, ws, D2)
    assert code == 1 and problems(out) == ["brief.failed-stage"]
    assert runs(ws)[-1]["stages"]["market"].startswith("failed: ^VIX")
    box["p"] = FakeProvider(bars=bars_until(D2))     # the cause is fixed: a re-run clears it
    assert daily(lv, ws, D2, "--model-free")[0] == 0
    assert validate_brief(lv, ws, D2)[0] == 0


def test_an_existing_brief_without_markers_is_not_overwritten(daily_ws, lv):
    ws, _ = daily_ws
    p = ws / "briefs" / f"brief-{D2}.md"
    p.write_text("---\ntype: brief\n---\nhand written\n")
    code, out = daily(lv, ws, D2)
    assert code == 1 and "FAILED at brief" in out and "not overwriting" in out
    assert p.read_text() == "---\ntype: brief\n---\nhand written\n"


# ---------------------------------------------------------------- model-free and the read
def test_model_free_brief_validates_without_a_read(daily_ws, lv):
    ws, _ = daily_ws
    assert daily(lv, ws, D2, "--model-free")[0] == 0
    brief = (ws / "briefs" / f"brief-{D2}.md").read_text()
    assert "model_free: true" in brief and "Model-free brief" in brief and "{{" not in brief
    code, out = validate_brief(lv, ws, D2)
    assert code == 0, out


def test_model_free_flag_waives_the_read_placeholder_only(daily_ws, lv):
    ws, _ = daily_ws
    assert daily(lv, ws, D2)[0] == 0
    p = ws / "briefs" / f"brief-{D2}.md"
    p.write_text(p.read_text().replace("model_free: false", "model_free: true"))
    assert validate_brief(lv, ws, D2)[0] == 0
    p.write_text(p.read_text() + "\n**Housekeeping:** {{fill me}}\n")   # below the rule still fails
    code, out = validate_brief(lv, ws, D2)
    assert code == 1 and problems(out) == ["brief.placeholder"]


def test_a_read_without_the_calls_section_fails(daily_ws, lv):
    ws, _ = daily_ws
    assert daily(lv, ws, D2)[0] == 0
    fill_read(ws, D2, "## What moved\n\nNothing to add.\n")
    code, out = validate_brief(lv, ws, D2)
    assert code == 1 and problems(out) == ["brief.read"]


GOOD_READ = """\
## Your calls today

1. **AAA** tripped its $95 starter at $94.00 (`trip 1/3`); add or pass. Case: [[2026-01-15-AAA-valuation-anchor]].

## What moved

The backdrop persisted: S&P 500 (SPY) $590.75, VIX 17.40 (+1.20 pts).
**AAA** $94.00 (-9.6%) is 6.0% below its ~$100 fair value.
"""


def test_a_filled_read_passes_and_a_number_absent_from_the_sources_fails(daily_ws, lv):
    ws, _ = daily_ws
    assert daily(lv, ws, D2)[0] == 0
    fill_read(ws, D2, GOOD_READ)
    code, out = validate_brief(lv, ws, D2)
    assert code == 0, out
    fill_read(ws, D2, GOOD_READ.replace("6.0% below", "6.3% below"))
    code, out = validate_brief(lv, ws, D2)
    assert code == 1 and problems(out) == ["brief.number"] and "'6.3%'" in out


def test_generated_block_does_not_count_against_the_read_budget(daily_ws, lv):
    ws, _ = daily_ws
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    cfg["brief"] = {"read_words_quiet": 60, "read_words_signal": 60, "total_words": 2500}
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    assert daily(lv, ws, D2)[0] == 0
    fill_read(ws, D2, GOOD_READ)
    assert validate_brief(lv, ws, D2)[0] == 0


# ---------------------------------------------------------------- sessions, not run dates
D3, D4 = "2026-03-04", "2026-03-05"   # Wednesday (no session: a market holiday) and Thursday


def bars_with(day: str):
    """The bars through D2, plus a session on `day` at each symbol's D2 close."""
    return {s: v + [(day, v[-1][1], True)] for s, v in bars_until(D2).items()}


def test_a_new_date_with_no_new_session_does_nothing_and_exits_0(daily_ws, lv):
    ws, box = daily_ws
    assert daily(lv, ws, D2)[0] == 0
    before, files = state(ws), tree(ws)
    code, out = daily(lv, ws, D3)                    # the provider still ends at D2
    assert code == 0, out
    assert out.strip() == (f"longview daily {D3}: no new session since {D2} (market closed or data not in yet): "
                           "nothing to do")
    assert state(ws) == before and state(ws)["clocks"]["AAA|starter"]["count"] == 1
    assert not (ws / "briefs" / f"brief-{D3}.md").exists()
    changed = {k for k in set(files) | set(tree(ws)) if files.get(k) != tree(ws).get(k)}
    assert changed - {"state/evidence.jsonl"} == {"state/runs.jsonl"}     # the evidence log dedupes the re-fetch
    line = runs(ws)[-1]
    assert line["date"] == D3 and line["exit"] == 0 and line["status"] == "no-session" and line["output"] is None
    assert line["session"] == D2 and line["stages"]["quotes"] == "ok"
    assert line["stages"]["tracker"].startswith(f"not run: no new session since {D2}")
    code, out = lv("status", "--workspace", str(ws), "--date", D3)
    assert f"daily {D2} ok → briefs/brief-{D2}.md · {D3}: no new session since {D2}" in out
    # the same holiday, previewed: the dry run says the same and writes no brief
    code, out = daily(lv, ws, D3, "--no-commit")
    assert code == 0 and out.strip().startswith(f"longview daily {D3} (dry run): no new session since {D2}")
    assert not (ws / "state" / "dry-run" / D3 / f"brief-{D3}.md").exists()
    assert runs(ws, dry=True)[-1]["status"] == "no-session"
    # the next session counts once, whatever happened in between
    box["p"] = FakeProvider(bars=bars_with(D4))
    code, out = daily(lv, ws, D4)
    assert code == 0 and (ws / "briefs" / f"brief-{D4}.md").is_file(), out
    assert state(ws)["clocks"]["AAA|starter"]["count"] == 2
    assert state(ws)["clocks"]["AAA|starter"]["dates"] == [D2, D4]
    assert "no new session" not in lv("status", "--workspace", str(ws), "--date", D4)[1]


def test_a_rerun_of_the_same_date_and_session_still_refreshes_the_brief(daily_ws, lv):
    ws, box = daily_ws
    assert daily(lv, ws, D2)[0] == 0
    assert daily(lv, ws, D3)[0] == 0                 # holiday: nothing
    fill_read(ws, D2, "## Your calls today\n\n**No calls today.**\n\n## What moved\n\nAAA closed at $94.00.\n")
    code, out = daily(lv, ws, D2)                    # D2 is the newest committed date: a refresh, not a rewind
    assert code == 0 and "already committed: clocks not advanced again" in out
    assert "AAA closed at $94.00." in (ws / "briefs" / f"brief-{D2}.md").read_text()
    assert state(ws)["clocks"]["AAA|starter"]["count"] == 1


def test_a_rerun_after_a_newer_close_shows_no_clock_advance_it_will_not_save(daily_ws, lv):
    ws, box = daily_ws
    assert daily(lv, ws, D3)[0] == 0                 # the morning run on D3 sees the D2 session
    assert state(ws)["sessions"][D3] == D2 and state(ws)["clocks"]["AAA|starter"]["count"] == 1
    box["p"] = FakeProvider(bars=bars_with(D3))      # the same day after the close
    code, out = daily(lv, ws, D3)
    assert code == 0 and f"clocks not advanced again (the {D3} close counts in the next run)" in out
    shown = json.loads((ws / "state/tracker" / f"tracker-{D3}.json").read_text())["rows"]["AAA"]["tiers"][0]
    assert shown["clock_after"] == 1 and not shown["advances"]
    assert "`trip 1/3`" in (ws / "briefs" / f"brief-{D3}.md").read_text()
    assert state(ws)["clocks"]["AAA|starter"]["count"] == 1 and state(ws)["sessions"][D3] == D2
    box["p"] = FakeProvider(bars=bars_with(D3))
    assert daily(lv, ws, D4)[0] == 0                 # the next morning counts the D3 session, once
    assert state(ws)["clocks"]["AAA|starter"]["dates"] == [D2, D3]


def test_a_back_fill_commits_its_own_session_and_a_back_filled_holiday_does_nothing(daily_ws, lv):
    ws, box = daily_ws
    box["p"] = FakeProvider(bars=bars_until(D1))
    assert daily(lv, ws, D1)[0] == 0
    box["p"] = FakeProvider(bars=bars_with(D4))      # today is D4; D2 was missed, D3 had no session
    code, out = daily(lv, ws, D2)
    assert code == 0 and f"closes for the {D2} session" in out, out
    assert state(ws)["sessions"] == {D1: D1, D2: D2}
    code, out = daily(lv, ws, D3)
    assert code == 0 and f"no new session since {D2}" in out
    code, out = daily(lv, ws, D4)
    assert code == 0 and f"closes for the {D4} session" in out
    assert state(ws)["clocks"]["AAA|starter"]["dates"] == [D2, D4]


def test_a_scheduled_brief_on_a_day_with_no_new_session_skips_the_agent_without_a_notice(daily_ws, lv):
    from longview import schedule as S
    ws, box = daily_ws
    assert daily(lv, ws, D2)[0] == 0
    calls, notices = [], []

    def step(cmd, timeout):
        name = "agent" if cmd[1] == "-p" else cmd[3]
        calls.append(name)
        return main(cmd[3:] + ["--date", D3]) if name == "daily" else 0

    code = S.Runner(ws, "brief", agent="/bin/claude", today=dt.date.fromisoformat(D3), runner=step,
                    notifier=lambda t, m: notices.append(t)).run()
    assert code == 0 and calls == ["daily"] and not notices
    line = runs(ws)[-1]
    assert line["job"] == "scheduled-brief" and line["exit"] == 0
    assert line["stages"]["daily"] == "ok" and line["stages"]["agent"].startswith(f"not run: no new session since {D2}")


def test_a_quotes_file_without_a_session_date_counts_the_run_date(daily_ws, lv, tmp_path):
    ws, box = daily_ws
    box["p"] = FakeProvider(errors={s: "network is off" for s in CLOSES})
    q = tmp_path / "q.json"
    q.write_text(json.dumps({"quotes": {"AAA": 94.0, "BBB": 43.0, "CCC": 231.0, "IDX": 201.0}}))
    for day in (D2, D3):
        code, out = daily(lv, ws, day, "--offline-quotes", str(q))
        assert code == 0 and "no new session" not in out, out
    st = state(ws)
    assert st["clocks"]["AAA|starter"] == {"count": 2, "count_since": None, "dates": [D2, D3]}
    assert st["sessions"] == {}
    assert runs(ws)[-1]["session"] == D3            # shown as the marks' date, as before


# ---------------------------------------------------------------- offline quotes
def test_offline_quotes_file_skips_the_fetch_and_is_recorded(daily_ws, lv, tmp_path):
    ws, box = daily_ws
    box["p"] = FakeProvider(errors={s: "network is off" for s in CLOSES})
    q = tmp_path / "q.json"
    q.write_text(json.dumps({"date": D2, "quotes": {"AAA": {"last": 94.0, "prev_close": 104.0},
                                                    "BBB": {"last": 43.0, "prev_close": 44.0},
                                                    "CCC": 231.0, "IDX": 201.0}}))
    code, out = daily(lv, ws, D2, "--offline-quotes", str(q))
    assert code == 0, out
    assert runs(ws)[-1]["stages"]["market"] == "skipped: offline quotes file supplied: no market fetch"
    ev = [json.loads(l) for l in (ws / "state/evidence.jsonl").read_text().splitlines()]
    assert any(e["source"] == "file" and e["symbol"] == "AAA" and e["value"] == 94.0 for e in ev)
    q.write_text(json.dumps({"date": D2, "quotes": {"AAA": 94.0}}))
    code, out = daily(lv, ws, D2, "--offline-quotes", str(q))
    assert code == 1 and "has no price for BBB, CCC, IDX" in out


# ---------------------------------------------------------------- the skill
def test_morning_brief_skill_is_agent_skill_format_and_names_real_commands():
    import re
    from longview.cli import build_parser
    text = (Path(__file__).parents[1] / "skills" / "morning-brief" / "SKILL.md").read_text()
    fm = yaml.safe_load(text.split("---\n")[1])
    assert fm["name"] == "morning-brief" and len(fm["description"]) > 100
    groups = set(build_parser()._subparsers._group_actions[0].choices)
    used = set(re.findall(r"`longview (\w+)", text))
    assert used and used <= groups, used - groups
