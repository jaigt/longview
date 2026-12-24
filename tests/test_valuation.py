"""As-of P/E: first-filed EPS, period identity by dates, Q4 derivation, splits, 8-K timing, n/m, coverage."""
import datetime as dt
import json

import pytest

from conftest import evidence
from longview.data import edgar

# ---------------------------------------------------------------- AAPL (recorded EDGAR + yfinance fixtures)
# AAPL split 4:1 on 2020-08-31. Everything filed for FY2020 Q1–Q3 is in pre-split units.


def pe_json(cli, sym, *dates):
    args = ["valuation", "pe-at", sym]
    for d in dates:
        args += ["--date", d]
    code, out, err = cli(*args, "--json")
    return code, (json.loads(out) if out.strip() else None), err


def test_split_inside_the_window_adjusts_first_filed_eps(data_ws, cli):
    code, res, _ = pe_json(cli, "AAPL", "2020-08-14", "2020-11-13")
    assert code == 0
    before, after = res
    q = {x["start"]: x for x in before["quarters"]}
    # first-filed, pre-split values divided by 4 — not the post-split re-casts filed later (1.25, 0.64, 0.65)
    assert [(q[k]["as_filed"], q[k]["split_divisor"]) for k in ("2019-09-29", "2019-12-29", "2020-03-29")] == \
        [(4.99, 4.0), (2.55, 4.0), (2.58, 4.0)]
    assert q["2019-09-29"]["eps"] == pytest.approx(4.99 / 4)
    # close is split-adjusted (459.63 pre-split / 4), not dividend-adjusted
    assert before["close"] == pytest.approx(114.9075)
    q4_fy19 = (55_256e6 - 41_570e6) / ((4_648_913e3 * 4 * 364 - 4_691_759e3 * 4 * 273) / 91)
    ttm = (4.99 + 2.55 + 2.58) / 4 + q4_fy19
    assert before["ttm_eps"] == pytest.approx(ttm)
    assert before["pe"] == pytest.approx(114.9075 / ttm)
    assert round(before["pe"], 1) == 35.0
    # after the split the FY2020 10-K is already in post-split units: no divisor for its inputs
    q4 = after["quarters"][-1]
    assert (q4["start"], q4["end"], q4["split_divisor"]) == ("2020-06-28", "2020-09-26", None)
    assert after["pe"] == pytest.approx(119.26 / after["ttm_eps"]) and round(after["pe"], 1) == 36.5


def test_fourth_quarter_is_fy_minus_nine_months_from_net_income_and_shares(data_ws, cli):
    _, res, _ = pe_json(cli, "AAPL", "2020-11-13")
    q4 = res[0]["quarters"][-1]
    assert q4["method"].startswith("derived: (NetIncomeLoss FY − 9M) ÷ implied Q4 diluted shares")
    assert "×1 (FY) and ×4 (9M)" in q4["method"]            # 9M shares were filed before the split
    fy_sh, nine_sh = 17_528_214e3, 4_404_695e3 * 4         # FY: 364 days, 9M: 273 days, Q4: 91 days
    q4_sh = (fy_sh * 364 - nine_sh * 273) / 91
    assert q4_sh == pytest.approx(17_256_521e3, rel=1e-6)  # the 10-K's own Q4 share count, to 6 digits
    assert q4["eps"] == pytest.approx((57_411e6 - 44_738e6) / q4_sh)
    assert {f["tag"] for f in q4["facts"]} == {"NetIncomeLoss", "WeightedAverageNumberOfDilutedSharesOutstanding"}


def test_restatement_is_ignored_in_favor_of_the_first_filed_value(data_ws, cli):
    # FY2009 was restated in a 10-K/A on 2010-01-25 (NI 5,704M → 8,235M; EPS 6.29 → 9.08).
    _, res, _ = pe_json(cli, "AAPL", "2010-04-21")
    q = {x["end"]: x for x in res[0]["quarters"]}
    q4 = q["2009-09-26"]
    nis = sorted(f["val"] for f in q4["facts"] if f["tag"] == "NetIncomeLoss")
    assert nis == [4_039e6, 5_704e6]                       # original FY and 9M, not 8,235M / 5,703M
    assert all(f["form"] in ("10-K", "10-Q") for f in q4["facts"])
    assert q4["eps"] * 28 == pytest.approx(1.82, abs=0.01)  # the originally reported Q4 FY09 EPS
    assert q["2009-06-27"]["as_filed"] == 1.35             # not the 2.01 re-cast filed in 2010


def test_earnings_8k_date_is_used_when_it_precedes_the_10q(data_ws, cli):
    code, res, _ = pe_json(cli, "AAPL", "2010-04-20", "2010-04-21")
    on_release, next_day = res
    # Q2 FY10: 8-K Item 2.02 accepted 2010-04-20 16:30 ET, 10-Q accepted 2010-04-21 16:39 ET
    assert on_release["pe"] is None and "coverage" in on_release        # after that day's close
    last = next_day["quarters"][-1]
    assert last["end"] == "2010-03-27" and last["known_via"] == "8-K Item 2.02 0001193125-10-087786"
    assert last["known_at"].startswith("2010-04-20T16:30")
    # Q1 FY10's 10-Q was accepted four minutes before its 8-K, so the 10-Q is its source
    assert next_day["quarters"][-2]["known_via"] == "10-Q 0001193125-10-012085"


def test_coverage_limit_is_stated(data_ws, cli):
    code, out, _ = cli("valuation", "pe-at", "AAPL", "--date", "2009-12-01")
    assert code == 0
    assert "TTM EPS n/a" in out and "EDGAR XBRL history starts in 2009" in out
    assert "first TTM is known from 2010-04-20 16:30 ET" in out


def test_history_reports_current_pe_and_percentile(data_ws, cli):
    ws = data_ws[0]
    code, out, _ = cli("valuation", "history", "AAPL", "--since", "2020-06-01", "--json")
    assert code == 0
    h = json.loads(out)
    assert h["from"] == "2020-06-01" and h["to"] == "2021-02-26"
    assert h["current"]["pe"] == pytest.approx(121.26 / h["current"]["ttm_eps"])
    allw = next(w for w in h["windows"] if w["window"] == "all")
    assert allw["sessions"] == h["sessions"] and allw["min"] <= allw["median"] <= allw["max"]
    assert 0 < allw["current_percentile"] <= 100
    _, text, _ = cli("valuation", "history", "AAPL", "--since", "2020-06-01")
    assert "coverage: EDGAR XBRL history starts in 2009" in text and "current (2021-02-26)" in text
    pe_ev = [e for e in evidence(ws) if e["field"] == "pe_ttm" and e["key"] == {"date": "2021-02-26"}]
    assert len(pe_ev) == 1 and len(pe_ev[0]["inputs"]) == 2


def test_valuation_appends_traceable_evidence(data_ws, cli):
    ws = data_ws[0]
    _, res, _ = pe_json(cli, "AAPL", "2020-08-14")
    ev = {e["id"]: e for e in evidence(ws)}
    pe = ev[res[0]["pe_evidence"]]
    assert pe["field"] == "pe_ttm" and pe["source"] == "longview"
    close, ttm = (ev[i] for i in pe["inputs"])
    assert close["field"] == "close" and close["value"] == 114.9075 and close["key"] == {"date": "2020-08-14"}
    quarters = [ev[i] for i in ttm["inputs"]]
    assert len(quarters) == 4 and all(q["field"] == "eps_quarter" for q in quarters)
    first = next(q for q in quarters if q["key"]["start"] == "2019-09-29")
    leaves = [ev[i] for i in first["inputs"]]
    assert {(l["field"], l["value"]) for l in leaves} == {("EarningsPerShareDiluted", 4.99), ("split", 4.0)}
    assert leaves[0]["request"]["url"].endswith("/us-gaap/EarningsPerShareDiluted.json")
    n = len(evidence(ws))
    pe_json(cli, "AAPL", "2020-08-14")
    assert len(evidence(ws)) == n                            # same data, same ids: nothing re-appended


# ---------------------------------------------------------------- synthetic filers
CIKS = {"GAIN": "0009999911", "LOSS": "0009999912", "FRGN": "0009999901", "LATE": "0009999921", "PRE": "0009999922",
        "ORD": "0009999923"}


def _fact(start, end, val, accn, filed, form, fy, fp):
    return {"start": start, "end": end, "val": val, "accn": accn, "fy": fy, "fp": fp, "form": form, "filed": filed}


def _concept(tag, unit, facts):
    return {"cik": 1, "taxonomy": "us-gaap", "tag": tag, "units": {unit: facts}}


def _submissions(rows):
    keys = ["accessionNumber", "filingDate", "reportDate", "acceptanceDateTime", "form", "items",
            "primaryDocument", "primaryDocDescription"]
    recent = {k: [] for k in keys}
    for accn, filed, form, items, accepted, *period in rows:
        for k, v in zip(keys, [accn, filed, period[0] if period else "", accepted, form, items, "doc.htm", form]):
            recent[k].append(v)
    return {"name": "Synthetic Co", "filings": {"recent": recent, "files": []}}


def _install(router, provider, sym, eps, ni, sh, filings, closes):
    cik = CIKS[sym]
    tickers = router.routes[edgar.TICKERS_URL]
    tickers[str(len(tickers))] = {"cik_str": int(cik), "ticker": sym, "title": f"{sym} synthetic"}
    router.routes[edgar.SUBMISSIONS_URL.format(cik=cik)] = _submissions(filings)
    for tag, unit, facts in (("EarningsPerShareDiluted", "USD/shares", eps), ("NetIncomeLoss", "USD", ni),
                             ("WeightedAverageNumberOfDilutedSharesOutstanding", "shares", sh)):
        if facts:
            router.routes[edgar.CONCEPT_URL.format(cik=cik, tag=tag)] = _concept(tag, unit, facts)
    from longview.data.prices import Bar
    provider.bars[sym] = [Bar(dt.date.fromisoformat(d), c, True) for d, c in closes]


# Calendar 2023 filer. Accession A3 is the Q3 10-Q, A4 the 10-K, A6 a 2024 10-Q that re-casts 2023 Q2.
FILINGS = [("A1", "2023-05-01", "10-Q", "", "2023-05-01T20:00:00.000Z"),
           ("A2", "2023-08-01", "10-Q", "", "2023-08-01T20:00:00.000Z"),
           ("A3", "2023-11-01", "10-Q", "", "2023-11-01T20:00:00.000Z"),
           ("K4", "2024-02-08", "8-K", "2.02,9.01", "2024-02-08T21:05:00.000Z"),
           ("A4", "2024-02-15", "10-K", "", "2024-02-15T21:00:00.000Z"),
           ("A5", "2024-05-01", "10-Q", "", "2024-05-01T20:00:00.000Z"),
           ("A6", "2024-08-01", "10-Q", "", "2024-08-01T20:00:00.000Z")]


def _gain(router, provider, sym="GAIN", filings=FILINGS, k_filed="2024-02-15"):
    eps = [_fact("2023-01-01", "2023-03-31", 1.00, "A1", "2023-05-01", "10-Q", 2023, "Q1"),
           _fact("2023-04-01", "2023-06-30", 0.90, "A2", "2023-08-01", "10-Q", 2023, "Q2"),
           # the same period re-cast a year later; its fy/fp describe the 2024 filing, not the period
           _fact("2023-04-01", "2023-06-30", 0.95, "A6", "2024-08-01", "10-Q", 2024, "Q2"),
           _fact("2023-07-01", "2023-09-30", 0.70, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
           _fact("2023-01-01", "2023-09-30", 2.60, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
           _fact("2023-01-01", "2023-12-31", 4.00, "A4", k_filed, "10-K", 2023, "FY"),
           _fact("2024-01-01", "2024-03-31", 1.10, "A5", "2024-05-01", "10-Q", 2024, "Q1")]
    ni = [_fact("2023-01-01", "2023-09-30", 270e6, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
          _fact("2023-01-01", "2023-12-31", 400e6, "A4", k_filed, "10-K", 2023, "FY")]
    sh = [_fact("2023-01-01", "2023-09-30", 104e6, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
          _fact("2023-01-01", "2023-12-31", 100e6, "A4", k_filed, "10-K", 2023, "FY")]
    _install(router, provider, sym, eps, ni, sh, filings,
             [("2024-02-08", 50.0), ("2024-02-09", 52.0), ("2024-05-02", 60.0), ("2024-08-02", 61.0)])


def test_q4_derivation_exact_arithmetic_and_fy_fp_ignored(data_ws, cli):
    _, router, provider = data_ws[0], data_ws[2], data_ws[1]
    _gain(router, provider)
    code, res, _ = pe_json(cli, "GAIN", "2024-02-08", "2024-02-09", "2024-08-02")
    assert code == 0
    pre, post, later = res
    assert pre["pe"] is None                                # 8-K accepted 16:05 ET: after the 02-08 close
    q4 = post["quarters"][-1]
    q4_sh = (100e6 * 365 - 104e6 * 273) / 92                # 88.13M: day-weighted remainder
    assert q4["eps"] == pytest.approx(130e6 / q4_sh)         # 1.4751, not FY EPS − 9M EPS = 1.40
    assert q4["known_via"] == "8-K Item 2.02 K4"
    assert post["ttm_eps"] == pytest.approx(1.00 + 0.90 + 0.70 + 130e6 / q4_sh)
    assert post["pe"] == pytest.approx(52.0 / post["ttm_eps"])
    # Q2 2023 is still 0.90 in August 2024: the 0.95 re-cast is later, and its fy=2024/fp=Q2 does not
    # make it a 2024 quarter (no 2024 Q2 exists, so the chain ends at 2024 Q1)
    q = {x["start"]: x for x in later["quarters"]}
    assert q["2023-04-01"]["eps"] == 0.90 and "2024-04-01" not in q
    assert later["ttm_eps"] == pytest.approx(0.90 + 0.70 + 130e6 / q4_sh + 1.10)


def test_negative_trailing_eps_prints_nm(data_ws, cli):
    _, router, provider = data_ws[0], data_ws[2], data_ws[1]
    eps = [_fact("2023-01-01", "2023-03-31", -0.50, "A1", "2023-05-01", "10-Q", 2023, "Q1"),
           _fact("2023-04-01", "2023-06-30", -0.40, "A2", "2023-08-01", "10-Q", 2023, "Q2"),
           _fact("2023-07-01", "2023-09-30", -0.30, "A3", "2023-11-01", "10-Q", 2023, "Q3")]
    ni = [_fact("2023-01-01", "2023-09-30", -120e6, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
          _fact("2023-01-01", "2023-12-31", -150e6, "A4", "2024-02-15", "10-K", 2023, "FY")]
    sh = [_fact("2023-01-01", "2023-09-30", 100e6, "A3", "2023-11-01", "10-Q", 2023, "Q3"),
          _fact("2023-01-01", "2023-12-31", 102e6, "A4", "2024-02-15", "10-K", 2023, "FY")]
    _install(router, provider, "LOSS", eps, ni, sh, FILINGS, [("2024-03-01", 10.0)])
    code, out, _ = cli("valuation", "pe-at", "LOSS", "--date", "2024-03-01")
    assert code == 0 and "P/E n/m" in out and "trailing EPS is zero or negative" in out
    code, out, _ = cli("valuation", "history", "LOSS")
    assert "P/E n/m" in out and "(every session n/m)" in out


def test_foreign_filer_is_unsupported(data_ws, cli):
    router = data_ws[2]
    router.routes[edgar.SUBMISSIONS_URL.format(cik=CIKS["FRGN"])] = _submissions(
        [("F1", "2024-04-30", "20-F", "", "2024-04-30T10:00:00.000Z"),
         ("F2", "2024-08-01", "6-K", "", "2024-08-01T10:00:00.000Z")])
    code, out, err = cli("valuation", "pe-at", "FRGN", "--date", "2024-06-03")
    assert code == 1 and "foreign filers are unsupported" in err and "coverage:" in err


# ---------------------------------------------------------------- which 8-K is a period's release
def _newest(data_ws, cli, sym, filings, dates, k_filed="2024-02-15"):
    """(end, known_via, known_at) of the newest quarter in the TTM at each date's close, for GAIN's facts
    filed the way `filings` has it."""
    from longview.data.prices import Bar
    _, provider, router = data_ws
    _gain(router, provider, sym, filings, k_filed)
    provider.bars[sym] = [Bar(dt.date.fromisoformat(d), 55.0, True) for d in dates]
    code, res, err = pe_json(cli, sym, *dates)
    assert code == 0, err
    return [(q["end"], q["known_via"], q["known_at"][:16]) for q in (r["quarters"][-1] for r in res)]


FY23 = ("2023-12-31", "8-K Item 2.02 K4", "2024-02-08T16:05")
K5 = ("K5", "2024-04-25", "8-K", "2.02,9.01", "2024-04-25T11:00:00.000Z")     # the Q1 2024 release, 07:00 ET
Q1_RELEASE = ("2024-03-31", "8-K Item 2.02 K5", "2024-04-25T07:00")
Q1_REPORT = ("2024-03-31", "10-Q A5", "2024-05-01T16:00")                     # accepted at the close: known from 05-02


@pytest.mark.parametrize("own, dates, q1", [
    ([K5], ["2024-04-24", "2024-04-25"], Q1_RELEASE),
    ([], ["2024-05-01", "2024-05-02"], Q1_REPORT)])              # no release of its own before the 10-Q
def test_a_late_release_for_the_prior_period_does_not_date_this_one(data_ws, cli, own, dates, q1):
    # FY2023's release (L1) came on 2024-04-02, two days after Q1 2024 ended, and the 10-K on 04-05.
    late = FILINGS[:3] + FILINGS[5:] + own + [("L1", "2024-04-02", "8-K", "2.02,9.01", "2024-04-02T12:00:00.000Z"),
                                              ("A4", "2024-04-05", "10-K", "", "2024-04-05T20:30:00.000Z")]
    assert _newest(data_ws, cli, "LATE", late, dates, k_filed="2024-04-05") == \
        [("2023-12-31", "8-K Item 2.02 L1", "2024-04-02T08:00"), q1]


def test_a_filer_catching_up_is_not_dated_from_last_years_release(data_ws, cli):
    # the Q1 10-Q went in five minutes before the FY2023 10-K; L1, filed 04-02, is FY2023's release
    late = FILINGS[:3] + [("L1", "2024-04-02", "8-K", "2.02,9.01", "2024-04-02T12:00:00.000Z"),
                          ("A5", "2024-05-01", "10-Q", "", "2024-05-01T20:00:00.000Z", "2024-03-31"),
                          ("A4", "2024-05-01", "10-K", "", "2024-05-01T20:05:00.000Z", "2023-12-31")]
    assert _newest(data_ws, cli, "LATE", late, ["2024-05-02"], k_filed="2024-05-01")[0] == Q1_REPORT


@pytest.mark.parametrize("release, dates, q1", [
    (K5, ["2024-04-24", "2024-04-25"], Q1_RELEASE),
    # filed ten minutes after the 10-Q: P1 is then the only 8-K before the 10-Q, and still not the release
    (("K5", "2024-05-01", "8-K", "2.02,9.01", "2024-05-01T20:10:00.000Z"), ["2024-05-01", "2024-05-02"], Q1_REPORT)])
def test_a_preliminary_8k_is_not_the_release(data_ws, cli, release, dates, q1):
    # Q1 2024: revenue ranges under Item 2.02 a week after the quarter ended (P1), ahead of the release
    p1 = ("P1", "2024-04-08", "8-K", "2.02,9.01", "2024-04-08T12:00:00.000Z")
    assert _newest(data_ws, cli, "PRE", FILINGS + [p1, release], dates) == [FY23, q1]


def test_an_ordinary_quarter_keeps_its_release_date(data_ws, cli):
    # around the release: an amended 10-K, an 8-K without Item 2.02, and an Item 2.02 8-K a week after the 10-Q
    other = [("X1", "2024-04-23", "10-K/A", "", "2024-04-23T20:30:00.000Z"),
             ("X2", "2024-04-29", "8-K", "5.07,7.01", "2024-04-29T20:30:00.000Z"),
             ("X3", "2024-05-09", "8-K", "2.02,7.01", "2024-05-09T20:30:00.000Z")]
    assert _newest(data_ws, cli, "ORD", FILINGS + [K5] + other, ["2024-04-24", "2024-04-25"]) == [FY23, Q1_RELEASE]


# ---------------------------------------------------------------- real filers the plain path missed
def _recorded(router, provider, sym, cik, fixture, closes, docs=None):
    """Routes trimmed from real EDGAR responses, plus the filings' XBRL instances named in `docs`."""
    from conftest import FIXTURES, load_fixture
    from longview.data.prices import Bar
    tickers = router.routes[edgar.TICKERS_URL]
    tickers[str(len(tickers))] = {"cik_str": int(cik), "ticker": sym, "title": sym}
    router.routes.update(load_fixture(fixture))
    for url, name in (load_fixture(docs) if docs else {}).items():
        router.docs[url] = (FIXTURES / name).read_bytes()
    provider.bars[sym] = [Bar(dt.date.fromisoformat(d), c, True) for d, c in closes]


def test_a_sixteen_week_fourth_quarter_counts_as_a_quarter(data_ws, cli):
    # Costco's fiscal 2026: three 12-week quarters (83 days each) and a 16-week fourth (111 days).
    _, provider, router = data_ws
    _recorded(router, provider, "COST", "0000909832", "edgar_cost.json", [("2026-12-11", 1048.88)])
    code, res, _ = pe_json(cli, "COST", "2026-12-11")
    assert code == 0
    q = res[0]["quarters"]
    assert [(x["start"], x["end"]) for x in q][-1] == ("2026-05-11", "2026-08-30")
    assert [x["as_filed"] for x in q[:3]] == [4.50, 4.58, 4.93] and q[3]["method"].startswith("derived: (NetIncomeLoss FY − 9M)")
    assert res[0]["ttm_eps"] == pytest.approx(20.76, abs=0.01)        # the 10-K's own FY2026 diluted EPS


def test_per_class_eps_comes_from_the_filings_own_xbrl(data_ws, cli):
    # Visa reports EPS per share class, so the API has none; ticker V is class A on the cover page.
    ws, provider, router = data_ws
    _recorded(router, provider, "V", "0001403161", "edgar_visa.json", [("2026-12-11", 429.40)], "instances_visa.json")
    code, res, _ = pe_json(cli, "V", "2026-12-11")
    assert code == 0
    r = res[0]
    assert "us-gaap:CommonClassAMember" in r["eps_note"] and "omits per-class facts" in r["eps_note"]
    assert [x["as_filed"] for x in r["quarters"][:3]] == [3.03, 3.14, 2.97]      # class A, not class C's 12-odd
    q4 = r["quarters"][3]
    # class A's diluted net income is the whole company's on an as-converted basis; its allocated
    # NetIncomeLoss (20,832M for the year) is not, and is rejected because it does not reproduce the EPS
    assert q4["method"].startswith("derived: (NetIncomeLossAvailableToCommonStockholdersDiluted[us-gaap:CommonClassAMember] FY − 9M)")
    assert r["ttm_eps"] == pytest.approx(12.32, abs=0.02)             # the 10-K's class A diluted EPS
    leaf = next(e for e in evidence(ws) if e["field"] == "EarningsPerShareDiluted[us-gaap:CommonClassAMember]")
    assert leaf["request"]["url"].endswith("_htm.xml")
    _, text, _ = cli("valuation", "history", "V")
    assert "note: EPS is V's share class (us-gaap:CommonClassAMember)" in text and "P/E 34.8x" in text


def test_class_is_chosen_by_the_cover_page_ticker():
    from conftest import FIXTURES
    from longview.data import classfacts as CF
    inst = CF.extract((FIXTURES / "instance_brk_10q.xml").read_bytes())
    # BRK.B is us-gaap:CommonClassBMember on the cover page; its EPS, basic only, is per brka:EquivalentClassBMember
    assert CF.choose(inst, "BRK-B") == ("EarningsPerShareBasic", "brka:EquivalentClassBMember",
                                        "WeightedAverageNumberOfSharesOutstandingBasic")
    assert CF.choose(inst, "BRK-A")[1] == "brka:EquivalentClassAMember"
    assert CF.choose(inst, "BRK27") is None and CF.choose(inst, "FWONK") is None    # a listed note; another filer

    def rows(tag, member):
        return [{"start": s, "end": e, "val": v, "accn": "X"} for t, m, s, e, v in inst["facts"] if (t, m) == (tag, member)]
    eps, sh = rows("EarningsPerShareBasic", "brka:EquivalentClassBMember"), rows(CF.EPS_TAGS[2][1], "brka:EquivalentClassBMember")
    total = [{"start": "2026-01-01", "end": "2026-09-30", "val": 26.92 * 2_150_404_500, "accn": "X"}]
    assert CF.reproduces(eps, sh, total) and not CF.reproduces(eps, sh, [{**total[0], "val": total[0]["val"] / 2}])
    with pytest.raises(edgar.EdgarError):
        CF.extract(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><xbrl/>')


def test_a_trailing_eps_whose_quarters_stopped_arriving_is_not_carried_forward(data_ws, cli):
    # Liberty Media's undimensioned EPS stops in 2016 (tracking stocks since), yet it files to this day.
    _, provider, router = data_ws
    _gain(router, provider)
    later = [("B1", "2024-11-01", "10-Q", "", "2024-11-01T20:00:00.000Z"),
             ("B2", "2025-05-01", "10-Q", "", "2025-05-01T20:00:00.000Z")]
    router.routes[edgar.SUBMISSIONS_URL.format(cik=CIKS["GAIN"])] = _submissions(FILINGS + later)
    from longview.data.prices import Bar
    provider.bars["GAIN"] += [Bar(dt.date(2024, 11, 11), 62.0, True), Bar(dt.date(2024, 11, 12), 63.0, True),
                              Bar(dt.date(2025, 6, 2), 70.0, True)]
    code, res, _ = pe_json(cli, "GAIN", "2024-11-11", "2024-11-12", "2025-06-02")
    assert code == 0
    assert res[0]["pe"] is not None                         # 225 days after the 2024-03-31 quarter end
    for r in res[1:]:
        assert r["pe"] is None and "newest quarter with EPS in EDGAR ended 2024-03-31" in r["reason"]
    assert "no diluted EPS for GAIN for periods after 2024-03-31" in res[2]["eps_note"]
    code, out, _ = cli("valuation", "history", "GAIN")
    assert code == 1 and "no TTM EPS at the latest close (2025-06-02)" in out and "the last session with one is 2024-11-11" in out


def _successor(router, provider):
    """SUCC took over GAIN's registration on 2024-07-01: new CIK, same business, its own 10-Qs from Q2 2024."""
    _gain(router, provider)
    CIKS["SUCC"] = "0009999913"
    eps = [_fact("2024-04-01", "2024-06-30", 1.20, "S1", "2024-08-01", "10-Q", 2024, "Q2"),
           _fact("2024-07-01", "2024-09-30", 1.30, "S2", "2024-11-01", "10-Q", 2024, "Q3")]
    _install(router, provider, "SUCC", eps, [], [],
             [("S0", "2024-07-01", "8-K12B", "", "2024-07-01T20:00:00.000Z"),
              ("S1", "2024-08-01", "10-Q", "", "2024-08-01T20:00:00.000Z"),
              ("S2", "2024-11-01", "10-Q", "", "2024-11-01T20:00:00.000Z")], [("2024-11-04", 66.0)])


def _set_predecessor(ws, mapping):
    import yaml
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    cfg["data"]["predecessor_cik"] = mapping
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))


def test_a_successor_registrant_is_named_and_read_with_its_predecessor(data_ws, cli):
    ws, provider, router = data_ws
    _successor(router, provider)
    code, out, _ = cli("valuation", "history", "SUCC")
    assert code == 1 and "no four contiguous quarters" in out
    assert "a successor registrant since 2024-07-01 (Form 8-K12B)" in out and "predecessor_cik: {SUCC:" in out
    _set_predecessor(ws, {"SUCC": int(CIKS["GAIN"])})
    code, res, _ = pe_json(cli, "SUCC", "2024-11-04")
    assert code == 0
    q = res[0]["quarters"]
    assert [x["known_via"].split()[-1] for x in q] == ["K4", "A5", "S1", "S2"]       # two from each registrant
    assert res[0]["ttm_eps"] == pytest.approx(130e6 / ((100e6 * 365 - 104e6 * 273) / 92) + 1.10 + 1.20 + 1.30)
    assert "predecessor CIK 0009999911" in res[0]["eps_note"]
