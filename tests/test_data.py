"""Data layer: quotes, evidence log, EDGAR fundamentals and filings, and the provider adapter."""
import datetime as dt
import json
import sys
import types

import pytest
import yaml

from conftest import FakeProvider, evidence
from longview.evidence import append_evidence, evidence_id, make_entry, read_evidence


# ---------------------------------------------------------------- evidence log
def test_evidence_ids_are_stable_and_the_log_only_grows(tmp_path):
    p = tmp_path / "state" / "evidence.jsonl"
    a = make_entry("fake", "AAA", "close", 95.0, key={"date": "2026-03-02"}, request={"symbol": "AAA"})
    b = make_entry("fake", "AAA", "close", 96.0, key={"date": "2026-03-03"})
    assert a["id"] == evidence_id("fake", "AAA", "close", {"date": "2026-03-02"}, 95.0)
    assert append_evidence(p, [a]) == 1
    first = p.read_text()
    again = make_entry("fake", "AAA", "close", 95.0, key={"date": "2026-03-02"})  # same datum, later fetch
    assert again["id"] == a["id"]
    assert append_evidence(p, [again, b]) == 1
    text = p.read_text()
    assert text.startswith(first) and len(text.splitlines()) == 2
    rows = read_evidence(p)
    assert [r["value"] for r in rows] == [95.0, 96.0]
    assert set(rows[0]) >= {"id", "ts", "source", "request", "symbol", "field", "key", "value"}
    # a different value for the same day is a different datum, so a different id
    assert make_entry("fake", "AAA", "close", 95.5, key={"date": "2026-03-02"})["id"] != a["id"]


# ---------------------------------------------------------------- quotes fetch
def bars(closes, last_complete=True):
    """{date: close} -> [(date, close, complete)], the latest bar's completeness given."""
    items = sorted(closes.items())
    return [(d, c, last_complete or i < len(items) - 1) for i, (d, c) in enumerate(items)]


DAYS = ["2026-03-02", "2026-03-03", "2026-03-04"]


def _provider(**over):
    data = {"AAA": bars(dict(zip(DAYS, [94.0, 95.0, 96.0]))),
            "BBB": bars(dict(zip(DAYS, [199.0, 200.0, 201.0]))),
            "CCC": bars(dict(zip(DAYS, [48.0, 49.0, 50.0]))),
            "ZZZ": bars(dict(zip(DAYS, [9.0, 10.0, 11.0])))}
    data.update(over)
    return FakeProvider(bars=data)


def _use(monkeypatch, provider, today="2026-03-04"):
    from longview.data import prices, quotes
    monkeypatch.setitem(prices.PROVIDERS, "fake", lambda: provider)
    monkeypatch.setattr(quotes, "_today", lambda: dt.date.fromisoformat(today))


def test_quotes_fetch_writes_a_file_the_tracker_reads(data_ws, cli, monkeypatch, run):
    ws = data_ws[0]
    _use(monkeypatch, _provider())
    code, out, _ = cli("quotes", "fetch")
    assert code == 0
    path = ws / "state" / "quotes" / "quotes-2026-03-04.json"
    data = json.loads(path.read_text())
    # levels names and the holdings-only symbol ZZZ; the cash equivalent MMF is not fetched
    assert data["quotes"] == {"AAA": 96.0, "BBB": 201.0, "CCC": 50.0, "ZZZ": 11.0}
    assert data["failures"] == {}
    assert "quotes-2026-03-04.json" in out
    code, out = run("render", "--quotes", str(path), "--date", "2026-03-04", "--json", str(ws / "o.json"))
    assert code == 0
    assert json.loads((ws / "o.json").read_text())["rows"]["AAA"]["spot"] == 96.0


def test_quotes_failed_symbol_is_recorded_and_exits_nonzero(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    p = _provider(ZZZ=bars({"2026-03-02": 9.0}))   # stale: nothing on 03-03 or 03-04
    p.errors["CCC"] = "HTTP 404"
    _use(monkeypatch, p)
    code, out, _ = cli("quotes", "fetch", "--date", "2026-03-04")
    assert code == 1
    data = json.loads((ws / "state" / "quotes" / "quotes-2026-03-04.json").read_text())
    assert set(data["quotes"]) == {"AAA", "BBB"}            # nothing invented or carried forward
    assert "HTTP 404" in data["failures"]["CCC"]
    assert "no completed regular-session bar dated 2026-03-04 (latest is 2026-03-02)" in data["failures"]["ZZZ"]
    assert "FAILED (2)" in out


def test_quotes_never_uses_an_unfinished_session(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    # 03-04 is still trading for every symbol: without --date the last completed session (03-03) is used
    _use(monkeypatch, _provider(**{s: bars(dict(zip(DAYS, v)), last_complete=False) for s, v in
                                   {"AAA": [94, 95, 96], "BBB": [199, 200, 201], "CCC": [48, 49, 50],
                                    "ZZZ": [9, 10, 11]}.items()}))
    code, _, _ = cli("quotes", "fetch")
    assert code == 0
    assert json.loads((ws / "state" / "quotes" / "quotes-2026-03-03.json").read_text())["quotes"]["AAA"] == 95
    code, _, _ = cli("quotes", "fetch", "--date", "2026-03-04")
    data = json.loads((ws / "state" / "quotes" / "quotes-2026-03-04.json").read_text())
    assert code == 1 and data["quotes"] == {}
    assert "has not closed yet" in data["failures"]["AAA"]


def _foreign_levels(ws):
    lv = yaml.safe_load((ws / "levels.yaml").read_text())
    lv["names"]["DDD"] = {"name": "Delta", "type": "ENTRY", "bucket": "Deep", "sleeves": ["core"],
                          "fair_cad": 3000, "fair_label": "~C$3,000", "spot_from": {"home": "DDD.TO", "fx": "USDCAD"},
                          "tiers": [{"name": "t1", "level": 1900}]}
    (ws / "levels.yaml").write_text(yaml.safe_dump(lv, sort_keys=False))
    (ws / "prose.md").write_text((ws / "prose.md").read_text().replace(
        "## Changelog", "### DDD — Delta\nACTIVE. t1 at $1,900. Fair ~C$3,000.\n\n## Changelog"))


def test_quotes_foreign_listing_priced_from_home_close_and_fx(data_ws, cli, monkeypatch, run):
    ws = data_ws[0]
    _foreign_levels(ws)
    p = _provider(**{"DDD.TO": bars({"2026-03-02": 2800.0, "2026-03-03": 2827.94}),   # Toronto shut on 03-04
                     "USDCAD=X": bars(dict(zip(DAYS, [1.38, 1.39, 1.3917])))})
    _use(monkeypatch, p)
    code, out, _ = cli("quotes", "fetch")
    assert code == 0
    path = ws / "state" / "quotes" / "quotes-2026-03-04.json"
    data = json.loads(path.read_text())
    assert "DDD" not in data["quotes"]                       # its thin US line is not fetched at all
    assert data["home"] == {"DDD.TO": 2827.94} and data["fx"] == {"USDCAD": 1.3917}
    assert data["detail"]["DDD.TO"]["bar_date"] == "2026-03-03"
    assert "bar dated 2026-03-03, no session on 2026-03-04" in out
    assert not any(c[0] == "DDD" for c in p.calls)
    _, out = run("render", "--quotes", str(path), "--date", "2026-03-04", "--json", str(ws / "o.json"))
    row = json.loads((ws / "o.json").read_text())["rows"]["DDD"]
    assert row["spot"] == pytest.approx(2827.94 / 1.3917)
    assert row["spot_src"].startswith("DDD.TO-implied @ 1.3917")
    assert row["fair"] == pytest.approx(3000 / 1.3917)


def test_a_holding_priced_from_its_home_listing_is_valued_at_that_price_not_cost(data_ws, cli, monkeypatch, run):
    ws = data_ws[0]
    _foreign_levels(ws)
    h = yaml.safe_load((ws / "holdings.yaml").read_text())
    h["sleeves"]["core"].append({"symbol": "DDD", "shares": 2, "cost_basis": 1500})
    (ws / "holdings.yaml").write_text(yaml.safe_dump(h))
    _use(monkeypatch, _provider(**{"DDD.TO": bars({"2026-03-04": 2827.94}),
                                   "USDCAD=X": bars(dict(zip(DAYS, [1.38, 1.39, 1.3917])))}))
    assert cli("quotes", "fetch")[0] == 0
    path = ws / "state" / "quotes" / "quotes-2026-03-04.json"
    spot = 2827.94 / 1.3917
    run("render", "--quotes", str(path), "--date", "2026-03-04", "--json", str(ws / "o.json"))
    w = json.loads((ws / "o.json").read_text())["sizing"]["core"]["weights"]["DDD"]
    assert w["mv"] == pytest.approx(2 * spot) and w["open_pnl"] == pytest.approx(2 * (spot - 1500))
    assert w["day_pnl"] is None


def test_a_holding_with_no_price_says_it_is_valued_at_cost(data_ws):
    from longview.config import load_config
    from longview.holdings import load_holdings
    ws, warnings = data_ws[0], []
    load_holdings(ws / "holdings.yaml", load_config(ws), {}, warnings)
    assert any("no quote; valued at its cost basis" in w for w in warnings), warnings


def test_quotes_failed_fx_names_the_dependent_symbol(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    _foreign_levels(ws)
    p = _provider(**{"DDD.TO": bars(dict(zip(DAYS, [2800.0, 2810.0, 2827.94])))})
    p.errors["USDCAD=X"] = "no data"
    _use(monkeypatch, p)
    code, _, _ = cli("quotes", "fetch", "--date", "2026-03-04")
    data = json.loads((ws / "state" / "quotes" / "quotes-2026-03-04.json").read_text())
    assert code == 1 and "USDCAD" not in data["fx"]
    assert data["failures"]["USDCAD"].endswith("needed for DDD")


def test_quotes_append_to_the_evidence_log(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    _use(monkeypatch, _provider())
    cli("quotes", "fetch")
    ev = evidence(ws)
    data = json.loads((ws / "state" / "quotes" / "quotes-2026-03-04.json").read_text())
    by_id = {e["id"]: e for e in ev}
    e = by_id[data["detail"]["AAA"]["evidence"]]
    assert (e["source"], e["symbol"], e["field"], e["value"], e["key"]) == ("fake", "AAA", "close", 96.0, {"date": "2026-03-04"})
    assert e["request"]["symbol"] == "AAA" and e["ts"]
    before = (ws / "state" / "evidence.jsonl").read_text()
    cli("quotes", "fetch")                                  # same data again: nothing new to append
    assert (ws / "state" / "evidence.jsonl").read_text() == before


# ---------------------------------------------------------------- yfinance adapter (stub module, no network)
class _Frame:
    def __init__(self, rows):
        self.index = [r[0] for r in rows]
        self._close = [r[1] for r in rows]

    def __getitem__(self, k):
        assert k == "Close"
        return self._close


class _Splits:
    def __init__(self, items):
        self._items = items

    def items(self):
        return iter(self._items)


def _stub_yf(monkeypatch, rows, splits=(), session_end=None, regular=None):
    calls = []

    class Ticker:
        def __init__(self, sym):
            self.sym = sym
            self.history_metadata = {"currentTradingPeriod": {"regular": {"end": session_end}}} if session_end else {}
            if regular:
                self.history_metadata["regularMarketPrice"], self.history_metadata["regularMarketTime"] = regular
            self.splits = _Splits(list(splits))

        def history(self, **kw):
            calls.append((self.sym, kw))
            return _Frame(rows)

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    return calls


def test_yfinance_adapter_marks_the_open_session_incomplete(monkeypatch):
    from zoneinfo import ZoneInfo
    from longview.data.prices import YFinanceProvider
    ny = ZoneInfo("America/New_York")
    rows = [(dt.datetime(2026, 3, d, tzinfo=ny), c) for d, c in ((2, 10.0), (3, 11.0), (4, 12.123456))]
    end = dt.datetime(2026, 3, 4, 16, 0, tzinfo=ny)
    calls = _stub_yf(monkeypatch, rows, session_end=end)
    during = YFinanceProvider(now=lambda: dt.datetime(2026, 3, 4, 15, 30, tzinfo=ny))
    b = during.daily_bars("AAA", dt.date(2026, 3, 1), dt.date(2026, 3, 4))
    assert [(x.close, x.complete) for x in b] == [(10.0, True), (11.0, True), (12.1235, False)]
    kw = calls[0][1]
    assert kw["auto_adjust"] is False and kw["prepost"] is False and kw["interval"] == "1d"
    settled = YFinanceProvider(now=lambda: dt.datetime(2026, 3, 4, 16, 25, tzinfo=ny))
    assert settled.daily_bars("AAA", dt.date(2026, 3, 1), dt.date(2026, 3, 4))[-1].complete


def test_yfinance_blank_row_takes_the_regular_market_price_of_that_day_only(monkeypatch):
    from zoneinfo import ZoneInfo
    from longview.data.prices import YFinanceProvider
    ny = ZoneInfo("America/New_York")
    at = lambda d, h, m=0: dt.datetime(2026, 12, d, h, m, tzinfo=ny)
    rows = [(at(23, 0), 460.21), (at(24, 0), float("nan"))]

    def last(now, price, stamp, session_end=at(24, 13)):
        _stub_yf(monkeypatch, rows, session_end=session_end, regular=(price, stamp))
        b = YFinanceProvider(now=lambda: now).daily_bars("MSFT", dt.date(2026, 12, 21), dt.date(2026, 12, 25))[-1]
        return b.date.day, b.close, b.complete

    assert last(at(24, 20), 466.63, at(24, 13)) == (24, 466.63, True)
    assert last(at(24, 20), 466.63, at(24, 13).timestamp()) == (24, 466.63, True)        # epoch seconds
    assert last(at(28, 8), 466.63, at(24, 13), at(28, 16)) == (24, 466.63, True)         # Yahoo on to the next session
    assert last(at(24, 11), 465.0, at(24, 11)) == (24, 465.0, False)                     # still trading: not a close
    assert last(at(24, 20), 460.21, at(23, 16)) == (23, 460.21, True)                    # another day's price
    assert last(at(24, 20), None, at(24, 13)) == (23, 460.21, True)
    assert last(at(24, 20), 466.63, None) == (23, 460.21, True)


def test_yfinance_adapter_splits_and_missing_package(monkeypatch):
    from longview.data.prices import ProviderUnavailable, YFinanceProvider
    _stub_yf(monkeypatch, [], splits=[(dt.datetime(2020, 8, 31, 9, 30), 4.0), (dt.datetime(2014, 6, 9, 9, 30), 7.0)])
    s = YFinanceProvider().splits("AAPL")
    assert [(x.date, x.ratio) for x in s] == [(dt.date(2014, 6, 9), 7.0), (dt.date(2020, 8, 31), 4.0)]
    assert YFinanceProvider().fx_symbol("usdcad") == "USDCAD=X"
    monkeypatch.setitem(sys.modules, "yfinance", None)     # import fails
    with pytest.raises(ProviderUnavailable, match="longview\\[yfinance\\]"):
        YFinanceProvider().daily_bars("AAA", dt.date(2026, 3, 1), dt.date(2026, 3, 4))


def test_tracker_does_not_import_yfinance(ws, run):
    from conftest import write_quotes
    sys.modules.pop("yfinance", None)
    run("render", "--quotes", write_quotes(ws, "q.json", {"AAA": 95.0, "BBB": 200.0, "CCC": 49.0}), "--date", "2026-03-02")
    assert "yfinance" not in sys.modules


# ---------------------------------------------------------------- EDGAR: contact, fundamentals, filings
def test_edgar_needs_a_contact(data_ws, cli):
    ws = data_ws[0]
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    del cfg["data"]["sec_contact"]
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg))
    code, _, err = cli("edgar", "filings", "AAPL")
    assert code == 2 and "sec_contact" in err and "LONGVIEW_SEC_CONTACT" in err


def test_edgar_contact_goes_in_the_user_agent_and_env_wins(data_ws, cli, monkeypatch):
    router = data_ws[2]
    cli("edgar", "filings", "AAPL", "--date", "2026-12-05", "--days", "3")
    assert {h["User-Agent"] for _, h in router.requests} == {"longview-tests contact@example.invalid"}
    monkeypatch.setenv("LONGVIEW_SEC_CONTACT", "env-contact@example.invalid")
    cli("edgar", "--refresh", "filings", "AAPL", "--date", "2026-12-05", "--days", "3")
    assert router.requests[-1][1]["User-Agent"] == "env-contact@example.invalid"


def test_fundamentals_merge_tags_compute_fcf_and_split_adjust(data_ws, cli):
    ws = data_ws[0]
    code, out, _ = cli("edgar", "fundamentals", "AAPL", "--json")
    assert code == 0
    rows = {r["year"]: r for r in json.loads(out)["rows"]}
    # revenue: SalesRevenueNet-era years and the ASC 606 tag years in one series
    assert rows[2017]["revenue"] == 229_234_000_000 and rows[2020]["revenue"] == 274_515_000_000
    assert rows[2020]["fcf"] == rows[2020]["cfo"] - rows[2020]["capex"] == 80_674_000_000 - 7_309_000_000
    # FY2017 EPS was last filed (FY2019 10-K) before the 2020 4:1 split: 9.21 → 2.3025 in today's units
    assert rows[2017]["diluted_eps"] == pytest.approx(9.21 / 4)
    assert rows[2020]["diluted_eps"] == pytest.approx(3.28)   # filed after the split: unchanged
    assert rows[2020]["roic"] is not None
    _, text, _ = cli("edgar", "fundamentals", "AAPL")
    assert "2020-08-31 4:1" in text and "XBRL history starts ~2009" in text
    ev = evidence(ws)
    assert any(e["field"] == "fcf" and e["source"] == "longview" and len(e["inputs"]) == 2 for e in ev)


def test_fundamentals_fill_eps_and_shares_from_the_share_class(data_ws, cli):
    from test_valuation import _recorded
    ws, provider, router = data_ws
    _recorded(router, provider, "V", "0001403161", "edgar_visa.json", [], "instances_visa.json")
    code, out, _ = cli("edgar", "fundamentals", "V", "--json")
    assert code == 0
    res = json.loads(out)
    row = res["rows"][-1]
    # class A's own figures from the FY2026 10-K, not class C's 49.30 on 12M shares
    assert (row["year"], row["diluted_eps"], row["diluted_shares"]) == (2026, 12.32, 1_907_000_000)
    assert row["fcf_per_share"] is None and row["net_income"] == 23_504_000_000
    assert res["tags_used"]["diluted_eps"] == "EarningsPerShareDiluted[us-gaap:CommonClassAMember]"
    assert "dEPS and Shrs(M) are V's share class (us-gaap:CommonClassAMember)" in res["eps_note"]
    eps = next(e for e in evidence(ws) if e["field"] == "diluted_eps")
    assert eps["request"]["url"].endswith("/000140316126000134/v-20260930_htm.xml")
    # AAPL has its EPS in the API: no filing instance is fetched for it
    n = len(router.requests)
    cli("edgar", "fundamentals", "AAPL")
    assert not [u for u, _ in router.requests[n:] if u.endswith(".xml")]


def test_fundamentals_name_a_successor_registrant_and_read_its_predecessor(data_ws, cli):
    from longview.data.edgar import COMPANYFACTS_URL
    from test_valuation import CIKS, _fact, _set_predecessor, _successor
    ws, provider, router = data_ws
    _successor(router, provider)

    def facts(*rows):
        return {"entityName": "Synthetic Co", "facts": {"us-gaap": {"Revenues": {"units": {"USD": list(rows)}}}}}
    router.routes[COMPANYFACTS_URL.format(cik=CIKS["SUCC"])] = facts(
        _fact("2024-07-01", "2024-09-30", 30e6, "S2", "2024-11-01", "10-Q", 2024, "Q3"))
    router.routes[COMPANYFACTS_URL.format(cik=CIKS["GAIN"])] = facts(
        _fact("2023-01-01", "2023-12-31", 100e6, "A4", "2024-02-15", "10-K", 2023, "FY"))
    code, _, err = cli("edgar", "fundamentals", "SUCC")
    assert code == 1 and "no annual 10-K data extracted" in err
    assert "a successor registrant since 2024-07-01 (Form 8-K12B)" in err and "predecessor_cik: {SUCC:" in err
    _set_predecessor(ws, {"SUCC": int(CIKS["GAIN"])})
    code, out, _ = cli("edgar", "fundamentals", "SUCC", "--json")
    res = json.loads(out)
    assert code == 0 and [(r["year"], r["revenue"]) for r in res["rows"]] == [(2023, 100e6)]
    assert "predecessor CIK 0009999911" in res["eps_note"]
    rev = next(e for e in evidence(ws) if e["field"] == "revenue" and e["symbol"] == "SUCC")
    assert rev["request"]["url"] == COMPANYFACTS_URL.format(cik=CIKS["GAIN"])
    _set_predecessor(ws, {"SUCC": "not a cik"})
    code, _, err = cli("edgar", "fundamentals", "SUCC")
    assert code == 2 and "data.predecessor_cik" in err


def _filings_window(cli, *extra):
    return cli("edgar", "filings", "AAPL", "--date", "2026-12-05", *extra)


def test_filings_material_found_exits_1(data_ws, cli):
    code, out, _ = _filings_window(cli, "--days", "51")
    assert code == 1
    assert "8-K          2026-11-02  2.02,9.01" in out and "10-K         2026-11-03" in out
    assert "424B2" not in out and " 4 " not in out


def test_filings_verified_negative_exits_0(data_ws, cli):
    code, out, _ = _filings_window(cli, "--days", "3")       # only Form 4s in 12-02..12-05
    assert code == 0 and "Verified negative" in out
    code, out, _ = _filings_window(cli, "--days", "3", "--all-forms")
    assert code == 1 and "FORM 4" in out


def test_filings_failure_is_not_a_verified_negative(data_ws, cli):
    from longview.data.edgar import SUBMISSIONS_URL
    router = data_ws[2]
    router.errors[SUBMISSIONS_URL.format(cik="0000320193")] = "HTTP 503 from data.sec.gov"
    code, out, _ = _filings_window(cli, "--days", "3")
    assert code == 3 and "NOT a verified negative" in out and "FAILED AAPL" in out


def test_filings_default_symbols_come_from_the_workspace(data_ws, cli):
    code, out, _ = cli("edgar", "filings", "--date", "2026-12-05", "--days", "3")
    # AAA/BBB/CCC (levels) and ZZZ (holdings) are not in the SEC map fixture; MMF is cash and skipped
    for s in ("AAA", "BBB", "CCC", "ZZZ"):
        assert f"{s} is not in SEC's ticker map" in out
    assert "MMF" not in out and code == 0


# ---------------------------------------------------------------- share-class tickers
def _stub_yf_by_symbol(monkeypatch, known):
    asked = []

    class Ticker:
        def __init__(self, sym):
            self.sym = sym
            self.history_metadata = {}
            self.splits = _Splits([])

        def history(self, **kw):
            asked.append(self.sym)
            return _Frame(known.get(self.sym, []))

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    return asked


def test_yfinance_retries_a_share_class_dot_as_a_hyphen_only_after_no_data(monkeypatch):
    from zoneinfo import ZoneInfo
    from longview.data.prices import ProviderError, YFinanceProvider
    ny = ZoneInfo("America/New_York")
    rows = [(dt.datetime(2026, 3, 3, tzinfo=ny), 400.0)]
    asked = _stub_yf_by_symbol(monkeypatch, {"BRK-B": rows, "CSU.TO": rows})
    p = YFinanceProvider(now=lambda: dt.datetime(2026, 3, 10, tzinfo=ny))
    start, end = dt.date(2026, 3, 1), dt.date(2026, 3, 4)
    assert p.daily_bars("BRK.B", start, end)[0].close == 400.0
    assert asked == ["BRK.B", "BRK-B"]
    assert p.request("BRK.B")["symbol"] == "BRK.B" and p.request("BRK.B")["requested_symbol"] == "BRK-B"
    asked.clear()
    assert p.daily_bars("CSU.TO", start, end)[0].close == 400.0
    assert asked == ["CSU.TO"] and "requested_symbol" not in p.request("CSU.TO")
    asked.clear()
    with pytest.raises(ProviderError, match="RR.L"):          # a foreign listing with no data keeps its own error
        p.daily_bars("RR.L", start, end)


def test_quotes_for_a_share_class_stay_keyed_by_the_workspace_spelling(data_ws, cli, monkeypatch):
    ws, provider, _ = data_ws
    (ws / "holdings.yaml").write_text((ws / "holdings.yaml").read_text() + "    - {symbol: BRK.B, shares: 2}\n")
    from longview.data import prices, quotes
    from longview.data.prices import YFinanceProvider
    yf = YFinanceProvider(now=lambda: dt.datetime(2026, 3, 10, tzinfo=dt.timezone.utc))
    real = {s: [(dt.datetime.fromisoformat(d + "T00:00:00+00:00"), b.close) for b in v for d in [b.date.isoformat()]]
            for s, v in _provider().bars.items()}
    real["BRK-B"] = [(dt.datetime(2026, 3, 4, tzinfo=dt.timezone.utc), 480.0)]
    _stub_yf_by_symbol(monkeypatch, real)
    monkeypatch.setitem(prices.PROVIDERS, "fake", lambda: yf)
    monkeypatch.setattr(quotes, "_today", lambda: dt.date(2026, 3, 4))
    cli("quotes", "fetch", "--date", "2026-03-04")
    data = json.loads((ws / "state" / "quotes" / "quotes-2026-03-04.json").read_text())
    assert data["quotes"]["BRK.B"] == 480.0 and "BRK-B" not in data["quotes"]
    ev = [e for e in evidence(ws) if e["symbol"] == "BRK.B"]
    assert ev and ev[0]["request"]["requested_symbol"] == "BRK-B"


# ---------------------------------------------------------------- cash equivalents
def test_cash_equivalent_is_quoted_and_valued_at_its_price(data_ws, cli, monkeypatch, run):
    ws = data_ws[0]
    _use(monkeypatch, _provider(MMF=bars(dict(zip(DAYS, [100.0, 100.5, 100.55])))))
    code, out, _ = cli("quotes", "fetch")
    assert code == 0 and "warning" not in out
    path = ws / "state" / "quotes" / "quotes-2026-03-04.json"
    data = json.loads(path.read_text())
    assert data["quotes"]["MMF"] == 100.55 and data["detail"]["MMF"]["role"] == "cash"
    assert data["failures"] == {} and data["warnings"] == []
    code, out = run("render", "--quotes", str(path), "--date", "2026-03-04", "--json", str(ws / "o.json"))
    assert code == 0 and "MMF" not in json.loads((ws / "o.json").read_text())["rows"]
    from longview.config import load_config
    from longview.holdings import load_holdings
    from longview.tracker import load_quotes
    h = load_holdings(ws / "holdings.yaml", load_config(ws), load_quotes([str(path)], []))
    assert h["core"]["cash"] == pytest.approx(50 * 100.55)


def test_cash_equivalent_without_a_quote_falls_back_to_one_dollar_with_a_warning(data_ws, cli, monkeypatch):
    ws = data_ws[0]
    _use(monkeypatch, _provider())          # no MMF bars
    code, out, _ = cli("quotes", "fetch")
    assert code == 0
    data = json.loads((ws / "state" / "quotes" / "quotes-2026-03-04.json").read_text())
    assert "MMF" not in data["quotes"] and data["failures"] == {}
    assert len(data["warnings"]) == 1 and "MMF" in data["warnings"][0] and "$1.00 a share" in data["warnings"][0]
    assert out.count("warning:") == 1
    from longview.config import load_config
    from longview.holdings import load_holdings
    assert load_holdings(ws / "holdings.yaml", load_config(ws), {})["core"]["cash"] == 50.0


def test_render_from_a_quotes_file_without_the_cash_equivalent_warns_once(data_ws, cli, monkeypatch, run, tmp_path):
    ws = data_ws[0]
    q = tmp_path / "q.json"
    q.write_text(json.dumps({"quotes": {"AAA": 10.0}}))
    code, out = run("render", "--quotes", str(q), "--date", "2026-03-04", "--json", str(ws / "o.json"))
    assert code == 0
    line = "MMF (cash equivalent, sleeve core): no quote; valued at $1.00 a share"
    assert json.loads((ws / "o.json").read_text())["warnings"].count(line) == 1, out
    q.write_text(json.dumps({"quotes": {"AAA": 10.0, "MMF": 100.55}}))
    code, out = run("render", "--quotes", str(q), "--date", "2026-03-04", "--json", str(ws / "o.json"))
    assert code == 0 and not any("MMF" in w for w in json.loads((ws / "o.json").read_text())["warnings"])


def test_yfinance_logger_is_silenced_without_touching_the_root_logger():
    import logging
    pytest.importorskip("yfinance")
    from longview.data.prices import YFinanceProvider
    root, other = logging.getLogger().level, logging.getLogger("urllib3").level
    YFinanceProvider._yf()
    assert logging.getLogger("yfinance").getEffectiveLevel() >= logging.CRITICAL
    assert logging.getLogger().level == root and logging.getLogger("urllib3").level == other
