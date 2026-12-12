"""`screen divergence`: point-in-time price vs EPS change, deterministic classes, evidence, default symbols."""
import datetime as dt
import json

import pytest

from conftest import evidence
from longview import screen as S
from longview.data.prices import Bar
from test_valuation import FILINGS, _fact, _gain, _install


def screen_json(cli, *args):
    code, out, err = cli("screen", "divergence", *args, "--json")
    return code, (json.loads(out) if out.strip() else None), err


# ---------------------------------------------------------------- classification (pure)
@pytest.mark.parametrize("p,e,cls", [
    (-0.30, 0.10, "gap"),               # the Lynch gap: price down, earnings up
    (0.05, 0.25, "gap"),                # flat price, gap exactly at the 20-point edge
    (0.00, 0.12, "mild-gap"),
    (-0.15, -0.02, "mild-gap"),         # EPS held (at the -2% edge) while price fell 15%
    (0.30, 0.50, "tracking"),           # earnings outran a rising price: not part 1 (price is not down or flat)
    (0.04, 0.06, "tracking"),
    (-0.20, -0.25, "falling-earnings"), # price fell with a falling earnings line
    (-0.40, -0.06, "falling-earnings"), # a 34-point gap, but EPS is falling: not a gap
    (0.40, 0.10, "inverse"),            # price ran 30 points ahead of earnings
    (0.02, -0.10, "inverse"),           # price rose while earnings fell
])
def test_classes_follow_the_documented_thresholds(p, e, cls):
    assert S.classify(p, e) == cls


def test_annualizing_makes_spans_comparable():
    assert S.annualize(0.21, 2) == pytest.approx(0.10)
    assert S.annualize(-0.19, 1) == -0.19
    assert S.shift_years(dt.date(2024, 2, 29), 1) == dt.date(2023, 2, 28)


# ---------------------------------------------------------------- the command on recorded AAPL data
def test_divergence_uses_the_eps_known_at_each_date(data_ws, cli):
    ws, provider, _ = data_ws
    provider.bars["AAPL"].append(Bar(dt.date(2020, 2, 26), 68.0, True))
    provider.bars["AAPL"].sort(key=lambda b: b.date)
    code, res, _ = screen_json(cli, "AAPL", "--date", "2021-02-26")
    assert code == 0 and res["from"] == "2020-02-26" and res["to"] == "2021-02-26"
    row = res["rows"][0]
    # the same figures `valuation pe-at` gives for each end of the window
    _, out, _ = cli("valuation", "pe-at", "AAPL", "--date", "2020-02-26", "--date", "2021-02-26", "--json")
    then, now = json.loads(out)
    assert row["start"]["ttm_eps"] == pytest.approx(then["ttm_eps"]) and row["end"]["ttm_eps"] == pytest.approx(now["ttm_eps"])
    assert row["price_change"] == pytest.approx(121.26 / 68.0 - 1)
    assert row["eps_change"] == pytest.approx(now["ttm_eps"] / then["ttm_eps"] - 1)
    assert row["pe_change"] == pytest.approx((1 + row["price_change"]) / (1 + row["eps_change"]) - 1)
    assert row["cls"] == S.classify(row["price_change"], row["eps_change"]) == "inverse"
    ev = {e["id"]: e for e in evidence(ws)}
    d = ev[row["evidence"]]
    assert d["field"] == "divergence" and d["value"]["class"] == "inverse"
    assert {ev[i]["field"] for i in d["inputs"]} == {"close", "ttm_eps"}


def _two_year_filer(router, provider, sym, q2024, closes):
    """2023: three quarters at 1.00 and a derived Q4 of 1.00 (TTM 4.00 by March 2024); 2024 Q1 and Q2 as given,
    Q3 at 1.00 again."""
    eps = [_fact("2023-01-01", "2023-03-31", 1.00, "A1", "2023-05-01", "10-Q", 2023, "Q1"),
           _fact("2023-04-01", "2023-06-30", 1.00, "A2", "2023-08-01", "10-Q", 2023, "Q2"),
           _fact("2023-07-01", "2023-09-30", 1.00, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
           _fact("2024-01-01", "2024-03-31", q2024[0], "A5", "2024-05-01", "10-Q", 2024, "Q1"),
           _fact("2024-04-01", "2024-06-30", q2024[1], "A6", "2024-08-01", "10-Q", 2024, "Q2"),
           _fact("2024-07-01", "2024-09-30", 1.00, "A7", "2024-11-01", "10-Q", 2024, "Q3")]
    ni = [_fact("2023-01-01", "2023-09-30", 300e6, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
          _fact("2023-01-01", "2023-12-31", 400e6, "A4", "2024-02-15", "10-K", 2023, "FY")]
    sh = [_fact("2023-01-01", "2023-09-30", 100e6, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
          _fact("2023-01-01", "2023-12-31", 100e6, "A4", "2024-02-15", "10-K", 2023, "FY")]
    _install(router, provider, sym, eps, ni, sh, FILINGS, closes)


def test_text_table_sorts_by_gap_and_lists_what_could_not_be_computed(data_ws, cli):
    from test_valuation import CIKS, _submissions
    from longview.data import edgar
    _, provider, router = data_ws
    # GAIN: price 100 → 80 while TTM EPS 4.00 → 4.50 · LOSS (here a flat filer): price and EPS unchanged
    _two_year_filer(router, provider, "GAIN", (1.20, 1.30), [("2024-03-01", 100.0), ("2025-03-03", 80.0)])
    _two_year_filer(router, provider, "LOSS", (1.00, 1.00), [("2024-03-01", 50.0), ("2025-03-03", 50.0)])
    router.routes[edgar.SUBMISSIONS_URL.format(cik=CIKS["FRGN"])] = _submissions(
        [("F1", "2024-04-30", "20-F", "", "2024-04-30T10:00:00.000Z")])
    code, res, _ = screen_json(cli, "LOSS", "GAIN", "NOPE", "FRGN", "--date", "2025-03-03")
    assert code == 0
    assert [(r["symbol"], r["cls"]) for r in res["rows"]] == [("GAIN", "gap"), ("LOSS", "tracking")]
    g = res["rows"][0]
    assert g["price_change"] == pytest.approx(-0.20) and g["eps_change"] == pytest.approx(0.125)
    assert g["gap"] == pytest.approx(0.325)
    assert {r["symbol"]: r["failure"] for r in res["not_computable"]} == {"NOPE": False, "FRGN": False}
    _, out, _ = cli("screen", "divergence", "LOSS", "GAIN", "NOPE", "FRGN", "--date", "2025-03-03")
    assert out.index("| GAIN |") < out.index("| LOSS |")
    assert "| GAIN | $100.00 (2024-03-01) | $80.00 (2025-03-03) | -20.0% | $4.00 | $4.50 | +12.5% | 25.0x → 17.8x | +32.5 | gap |" in out
    assert "NOPE is not in SEC's ticker map" in out and "foreign filers are" in out
    assert "classes (annualized changes)" in out


def test_a_span_reaching_before_the_first_trailing_eps_is_not_computable(data_ws, cli):
    _, provider, router = data_ws
    _two_year_filer(router, provider, "GAIN", (1.20, 1.30), [("2023-03-01", 100.0), ("2025-03-03", 80.0)])
    code, res, _ = screen_json(cli, "GAIN", "--date", "2025-03-03", "--years", "2")
    # 2023-03-01 has no four known quarters yet: not computable, not a failure
    assert code == 0 and "no trailing EPS known at the start date" in res["not_computable"][0]["reason"]


def test_a_missing_close_is_a_failure_and_exits_1(data_ws, cli):
    _, provider, router = data_ws
    _gain(router, provider)   # no bar within 10 days before 2023-08-02
    code, res, _ = screen_json(cli, "GAIN", "--date", "2024-08-02")
    assert code == 1 and res["rows"] == []
    (bad,) = res["not_computable"]
    assert bad["symbol"] == "GAIN" and "no close for the start date" in bad["reason"] and bad["failure"]


def test_negative_eps_is_not_computable_with_the_reason(data_ws, cli):
    _, provider, router = data_ws
    eps = [_fact("2023-01-01", "2023-03-31", -0.50, "A1", "2023-05-01", "10-Q", 2023, "Q1"),
           _fact("2023-04-01", "2023-06-30", -0.40, "A2", "2023-08-01", "10-Q", 2023, "Q2"),
           _fact("2023-07-01", "2023-09-30", -0.30, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
           _fact("2024-01-01", "2024-03-31", -0.10, "A5", "2024-05-01", "10-Q", 2024, "Q1"),
           _fact("2024-04-01", "2024-06-30", -0.10, "A6", "2024-08-01", "10-Q", 2024, "Q2"),
           _fact("2024-07-01", "2024-09-30", -0.10, "A7", "2024-11-01", "10-Q", 2024, "Q3")]
    ni = [_fact("2023-01-01", "2023-09-30", -120e6, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
          _fact("2023-01-01", "2023-12-31", -150e6, "A4", "2024-02-15", "10-K", 2023, "FY")]
    sh = [_fact("2023-01-01", "2023-09-30", 100e6, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
          _fact("2023-01-01", "2023-12-31", 102e6, "A4", "2024-02-15", "10-K", 2023, "FY")]
    _install(data_ws[2], data_ws[1], "LOSS", eps, ni, sh, FILINGS, [("2024-03-01", 10.0), ("2025-03-03", 8.0)])
    code, res, _ = screen_json(cli, "LOSS", "--date", "2025-03-03")
    assert code == 0
    (bad,) = res["not_computable"]
    assert "zero or negative" in bad["reason"] and not bad["failure"]


def test_default_symbols_come_from_levels_holdings_watchlist_and_bench(data_ws):
    ws = data_ws[0]
    (ws / "context").mkdir()
    (ws / "context/watchlist.md").write_text(
        "# Watchlist\n\n<!--\n    ### XXX — Example\n-->\n\n## Watching\n\n### DDD — Delta Corp\n- **View:** x\n")
    (ws / "context/bench.md").write_text(
        "# Bench\n\n## Roster\n\n| Name | Bucket | Gets interesting at |\n|---|---|---|\n"
        "| EEE | Compounder | ~$10 |\n| [[FFF]] Foxtrot | Value | ~$5 |\n\n## Candidate queue\n\n| GGG | x |\n")
    from longview.config import load_config
    from longview.store import Workspace
    cfg = load_config(ws)
    syms = S.default_symbols(cfg, Workspace(cfg).load_levels())
    # levels names, then held active names (ZZZ; MMF is cash), then watchlist, then bench roster only
    assert syms == ["AAA", "BBB", "CCC", "ZZZ", "DDD", "EEE", "FFF"]


def test_screen_needs_an_sec_contact(data_ws, cli):
    import yaml
    ws = data_ws[0]
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    del cfg["data"]["sec_contact"]
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg))
    code, _, err = cli("screen", "divergence", "AAPL")
    assert code == 2 and "SEC EDGAR needs a contact" in err
