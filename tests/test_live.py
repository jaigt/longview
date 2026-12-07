"""Live smoke test against yfinance and SEC EDGAR. Skipped unless LONGVIEW_LIVE=1.

    LONGVIEW_LIVE=1 uv run --extra yfinance pytest -q tests/test_live.py

The EDGAR part also needs LONGVIEW_SEC_CONTACT (SEC refuses anonymous clients on www.sec.gov).
"""
import datetime as dt
import json
import os

import pytest
import yaml

pytestmark = pytest.mark.skipif(os.environ.get("LONGVIEW_LIVE") != "1",
                                reason="live network smoke test: set LONGVIEW_LIVE=1")

LEVELS = {"version": 1, "names": {
    "AAPL": {"type": "ENTRY", "bucket": "B", "tiers": [{"name": "t", "level": 1}]},
    "RY": {"type": "ENTRY", "bucket": "B", "fair_cad": 100, "spot_from": {"home": "RY.TO", "fx": "USDCAD"},
           "tiers": [{"name": "t", "level": 1}]}}}


@pytest.fixture
def live_ws(tmp_path):
    cfg = {"version": 1, "buckets": {"B": {"ceilings": {"normal": 0.2, "hard": 0.25}}},
           "sleeves": {"main": {}}, "paths": {"holdings": None}}
    (tmp_path / "longview.yaml").write_text(yaml.safe_dump(cfg))
    (tmp_path / "levels.yaml").write_text(yaml.safe_dump(LEVELS))
    return tmp_path


def test_live_quotes_fetch(live_ws, capsys):
    pytest.importorskip("yfinance")
    from longview.cli import main
    code = main(["quotes", "--workspace", str(live_ws), "fetch"])
    out = capsys.readouterr().out
    assert code == 0, out
    f = next((live_ws / "state" / "quotes").glob("quotes-*.json"))
    data = json.loads(f.read_text())
    assert data["quotes"]["AAPL"] > 0 and data["home"]["RY.TO"] > 0 and 1 < data["fx"]["USDCAD"] < 2
    assert dt.date.fromisoformat(data["date"]) >= dt.date.today() - dt.timedelta(days=6)


def test_live_splits():
    pytest.importorskip("yfinance")
    from longview.data.prices import YFinanceProvider
    s = {(x.date.isoformat(), x.ratio) for x in YFinanceProvider().splits("AAPL")}
    assert ("2020-08-31", 4.0) in s and ("2014-06-09", 7.0) in s


def test_live_edgar_pe_at(live_ws, capsys):
    pytest.importorskip("yfinance")
    if not os.environ.get("LONGVIEW_SEC_CONTACT"):
        pytest.skip("set LONGVIEW_SEC_CONTACT to your SEC User-Agent contact")
    from longview.cli import main
    code = main(["valuation", "--workspace", str(live_ws), "pe-at", "AAPL", "--date", "2020-08-14", "--json"])
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and round(res[0]["pe"], 1) == 35.0
    code = main(["edgar", "--workspace", str(live_ws), "filings", "AAPL", "--days", "120"])
    assert code in (0, 1)
