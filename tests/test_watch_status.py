"""`quotes fetch SYM...`, `longview watch` and `longview status`, offline with the stub provider."""
import datetime as dt
import json

from conftest import FakeProvider, evidence

DAYS = ["2026-03-02", "2026-03-03", "2026-03-04"]


def _bars(closes, last_complete=True):
    items = list(zip(DAYS, closes))
    return [(d, c, last_complete or i < len(items) - 1) for i, (d, c) in enumerate(items)]


def _use(monkeypatch, provider, today="2026-03-04"):
    from longview.data import prices, quotes
    monkeypatch.setitem(prices.PROVIDERS, "fake", lambda: provider)
    monkeypatch.setattr(quotes, "_today", lambda: dt.date.fromisoformat(today))


def _tracked(**over):
    data = {"AAA": _bars([94.0, 95.0, 96.0]), "BBB": _bars([199.0, 200.0, 201.0]),
            "CCC": _bars([48.0, 49.0, 50.0]), "ZZZ": _bars([9.0, 10.0, 11.0])}
    data.update(over)
    return FakeProvider(bars=data)


# ---------------------------------------------------------------- quotes fetch SYM...
def test_fetch_named_symbols_records_evidence_and_leaves_tracker_quotes_alone(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    _use(monkeypatch, _tracked(XYZ=_bars([50.0, 52.0, 49.4])))
    code, out, _ = cli("quotes", "fetch", "xyz")
    assert code == 0
    assert not (ws / "state" / "quotes").exists()              # the tracker's quotes file is untouched
    assert "XYZ" in out and "49.4000" in out and "-5.00%" in out
    ev = {(e["symbol"], e["key"]["date"]): e for e in evidence(ws)}
    assert ev[("XYZ", "2026-03-04")]["value"] == 49.4
    assert ev[("XYZ", "2026-03-03")]["value"] == 52.0
    assert ev[("XYZ", "2026-03-04")]["id"] in out


def test_fetch_named_symbols_uses_each_symbols_latest_completed_bar(data_ws, cli, monkeypatch):
    # XYZ's 03-04 session is still open, and OTH's market had no 03-04 session at all
    _use(monkeypatch, _tracked(XYZ=_bars([50.0, 52.0, 53.0], last_complete=False),
                               OTH=[("2026-03-02", 10.0, True), ("2026-03-03", 11.0, True)]))
    code, out, _ = cli("quotes", "fetch", "XYZ", "OTH", "--json")
    assert code == 0
    rows = json.loads(out)["rows"]
    assert rows["XYZ"]["bar_date"] == "2026-03-03" and rows["XYZ"]["close"] == 52.0
    assert rows["OTH"]["bar_date"] == "2026-03-03" and rows["OTH"]["change_pct"] == 10.0


def test_fetch_named_symbols_with_date_needs_that_session_and_fails_loudly(data_ws, cli, monkeypatch):
    p = _tracked(XYZ=_bars([50.0, 52.0, 53.0]), OTH=[("2026-03-02", 10.0, True)])
    p.errors["BAD"] = "HTTP 404"
    _use(monkeypatch, p)
    code, out, _ = cli("quotes", "fetch", "XYZ", "OTH", "BAD", "--date", "2026-03-03")
    assert code == 1
    assert "XYZ" in out and "52.0000" in out
    assert "OTH: no completed regular-session bar dated 2026-03-03 (latest is 2026-03-02)" in out
    assert "BAD: BAD: HTTP 404" in out
    assert not any(e["symbol"] in ("OTH", "BAD") for e in evidence(data_ws[0]))


# ---------------------------------------------------------------- watch
def _runs(ws):
    return [json.loads(l) for l in (ws / "state" / "runs.jsonl").read_text().splitlines()]


def test_watch_fetches_and_appends_trips_once_per_session(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    _use(monkeypatch, _tracked(AAA=_bars([94.0, 95.0, 89.0])))          # AAA starter is 90
    code, out, _ = cli("watch", "--date", "2026-03-04")
    assert code == 0, out
    assert (ws / "state" / "quotes" / "quotes-2026-03-04.json").exists()
    log = (ws / "alerts-log.md").read_text()
    assert "- 2026-03-04 — AAA $89.00 reached ≤90 trip" in log
    assert "appended to alerts-log" in out
    # a second run for the same session (a weekend re-run) appends nothing new
    code, out, _ = cli("watch", "--date", "2026-03-07")
    assert code == 0 and (ws / "alerts-log.md").read_text() == log
    assert "not re-appended" in out
    line = _runs(ws)[-1]
    assert line["job"] == "watch" and line["session"] == "2026-03-04" and line["exit"] == 0


def test_watch_dry_run_does_not_append(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    _use(monkeypatch, _tracked(AAA=_bars([94.0, 95.0, 89.0])))
    before = (ws / "alerts-log.md").read_text()
    code, out, _ = cli("watch", "--date", "2026-03-04", "--dry-run")
    assert code == 0 and "would append" in out
    assert (ws / "alerts-log.md").read_text() == before


def test_watch_names_the_failed_stage_and_still_checks_the_closes_it_has(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    p = _tracked(AAA=_bars([94.0, 95.0, 89.0]))
    p.errors["CCC"] = "HTTP 500"
    _use(monkeypatch, p)
    code, out, err = cli("watch", "--date", "2026-03-04")
    assert code == 1
    assert "FAILED at quotes" in err
    assert "quotes  failed: no close for CCC" in out
    assert "2026-03-04 — AAA" in (ws / "alerts-log.md").read_text()     # the true trip is still logged
    line = _runs(ws)[-1]
    assert line["exit"] == 1 and line["stages"]["quotes"].startswith("failed")


def test_watch_with_no_provider_fails_at_quotes(data_ws, cli, monkeypatch):
    from longview.data import prices
    from longview.data.prices import ProviderUnavailable

    def broken():
        raise ProviderUnavailable("the yfinance price provider needs the yfinance package")
    monkeypatch.setitem(prices.PROVIDERS, "fake", broken)
    code, out, err = cli("watch", "--date", "2026-03-04")
    assert code == 1 and "FAILED at quotes" in err and "needs the yfinance package" in out
    assert "watch   not run" in out


# ---------------------------------------------------------------- status
def test_status_reports_last_daily_reviews_and_new_alerts(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    code, out, _ = cli("status", "--date", "2026-03-04")
    assert code == 0 and "no daily run yet" in out and "reviews due: 0" in out
    state = ws / "state"
    state.mkdir(exist_ok=True)
    (state / "runs.jsonl").write_text(
        json.dumps({"job": "daily", "date": "2026-03-03", "mode": "commit", "stages": {"quotes": "ok"},
                    "output": "briefs/brief-2026-03-03.md", "exit": 0}) + "\n"
        + json.dumps({"date": "2026-03-04", "mode": "dry-run", "stages": {}, "exit": 1}) + "\n")
    (ws / "alerts-log.md").write_text((ws / "alerts-log.md").read_text()
                                      + "- 2026-03-03 — BBB $185.00 reached ≤190 trip (Growth / ADD · starter)\n")
    _, out, _ = cli("status", "--date", "2026-03-04")
    assert "daily 2026-03-03 ok → briefs/brief-2026-03-03.md" in out      # the dry run is not the last run
    assert "new alerts since 2026-03-03: 1 (BBB)" in out                  # the 2026-01-02 AAA line is old
    with open(state / "runs.jsonl", "a") as f:
        f.write(json.dumps({"job": "daily", "date": "2026-03-04", "mode": "commit",
                            "stages": {"quotes": "failed: no close for AAA", "tracker": "not run"},
                            "exit": 1}) + "\n")
        f.write(json.dumps({"job": "watch", "date": "2026-03-04", "mode": "commit",
                            "stages": {"quotes": "failed: x", "watch": "ok"}, "exit": 1}) + "\n")
    _, out, _ = cli("status", "--date", "2026-03-04")
    assert "daily 2026-03-04 FAILED at quotes" in out and "watch 2026-03-04 FAILED at quotes" in out
