import json
import shutil
from pathlib import Path

import pytest
import yaml

CONFIG = {
    "version": 1,
    "paths": {"levels": "levels.yaml", "prose": "prose.md", "state_dir": "state",
              "alerts_log": "alerts-log.md", "holdings": "holdings.yaml"},
    "aliases": {"CCC": "CCX"},
    "buckets": {
        "Growth": {"ceilings": {"normal": 0.20, "hard": 0.25}, "add_zone_vs_fair": 0.02,
                   "on_trip": "Scale-in candidate."},
        "Deep": {"ceilings": {"normal": 0.08, "hard": 0.10}, "on_trip": "Real discount."},
    },
    "sleeves": {
        "core": {"label": "core acct", "cash_equivalents": ["MMF"], "broker_accounts": ["A1", "A2"]},
        "side": {"label": "side acct", "cash_equivalents": ["MMF"], "broker_accounts": ["B2"],
                 "add_size": 1000, "name_cap": 4000, "cash_floor": 1000},
    },
}

LEVELS = """\
version: 1
proximity_band_pct: 10
move_flag_pct: 3
names:
  AAA:
    name: Alpha
    type: ENTRY
    bucket: Deep
    sleeves: [core, side]
    fair: 100
    fair_label: "~$100"
    tiers:
      - {name: starter, level: 90, clock_reset: 2026-01-01}
  BBB:
    name: Beta
    type: ADD
    bucket: Growth
    sleeves: [core]
    fair: 200
    fair_label: "~$200"
    tiers:
      - {name: starter, level: 190}
      - {name: fat pitch, level: 160}
  CCC:
    name: Gamma
    type: ENTRY
    bucket: Growth
    sleeves: [side]
    fair: 50
    fair_label: "~$50"
    tiers:
      - {name: t1, level: 45}
"""

PROSE = """\
# Config

## Active

### AAA — Alpha
ACTIVE. Starter at $90. Fair ~$100.

### BBB — Beta
ACTIVE. Starter at $190, fat pitch at $160. Fair ~$200.

### CCX — Gamma
ACTIVE. Tier t1 at $45. Fair ~$50.

## Changelog
"""

HOLDINGS = """\
sleeves:
  core:
    - {symbol: AAA, shares: 1, cost_basis: 80}
    - {symbol: BBB, shares: 3, cost_basis: 150}
    - {symbol: ZZZ, shares: 100, cost_basis: 9}
    - {symbol: MMF, shares: 50}
  side:
    - {symbol: CCC, shares: 20, cost_basis: 40}
    - {symbol: MMF, shares: 5000}
"""

ALERTS = "# Alerts\n\n- 2026-01-02 — AAA $89.00 reached ≤90 trip (Value / ENTRY · starter)\n"


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "longview.yaml").write_text(yaml.safe_dump(CONFIG, sort_keys=False))
    (tmp_path / "levels.yaml").write_text(LEVELS)
    (tmp_path / "prose.md").write_text(PROSE)
    (tmp_path / "holdings.yaml").write_text(HOLDINGS)
    (tmp_path / "alerts-log.md").write_text(ALERTS)
    return tmp_path


def write_quotes(ws: Path, name: str, prices: dict, prev: dict | None = None) -> str:
    data = {s: {"last": p, "prev_close": (prev or {}).get(s, p)} for s, p in prices.items()}
    path = ws / name
    path.write_text(json.dumps(data))
    return str(path)


@pytest.fixture
def run(ws, capsys):
    from longview.cli import main

    def _run(*args):
        code = main(["tracker", "--workspace", str(ws), *args])
        return code, capsys.readouterr().out
    return _run


# ---------------------------------------------------------------- data layer helpers
import datetime as dt

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


class FakeProvider:
    """In-memory PriceProvider: {symbol: [(date, close, complete)]}, {symbol: [(date, ratio)]}."""
    name = "fake"

    def __init__(self, bars=None, splits=None, errors=None):
        from longview.data.prices import Bar, Split
        self.bars = {s: [Bar(dt.date.fromisoformat(d), c, comp) for d, c, comp in v] for s, v in (bars or {}).items()}
        self._splits = {s: [Split(dt.date.fromisoformat(d), r) for d, r in v] for s, v in (splits or {}).items()}
        self.errors = errors or {}
        self.calls = []

    @classmethod
    def from_fixture(cls, name="prices_aapl.json"):
        data = load_fixture(name)
        return cls(bars={s: [(d, c, True) for d, c in sorted(v["bars"].items())] for s, v in data.items() if s[0] != "_"},
                   splits={s: v["splits"] for s, v in data.items() if s[0] != "_"})

    def daily_bars(self, symbol, start, end):
        from longview.data.prices import ProviderError
        self.calls.append((symbol, start, end))
        if symbol in self.errors:
            raise ProviderError(f"{symbol}: {self.errors[symbol]}")
        out = [b for b in self.bars.get(symbol, []) if start <= b.date <= end]
        if not out:
            raise ProviderError(f"{symbol}: no daily bars for {start}..{end}")
        return out

    def splits(self, symbol):
        return list(self._splits.get(symbol, []))

    def fx_symbol(self, pair):
        return f"{pair}=X"

    def request(self, symbol, start=None, end=None):
        return {"provider": self.name, "symbol": symbol, "start": str(start), "end": str(end)}


class EdgarRouter:
    """Stands in for longview.data.edgar.http_get_json: URL -> fixture JSON, else 404. `docs` does the
    same for http_get (raw documents, such as a filing's XBRL instance)."""

    def __init__(self):
        from longview.data import edgar
        self.routes = {
            edgar.TICKERS_URL: load_fixture("company_tickers.json"),
            "https://data.sec.gov/submissions/CIK0000320193.json": load_fixture("submissions_aapl.json"),
            "https://data.sec.gov/submissions/CIK0000320193-submissions-001.json": load_fixture("submissions_aapl_001.json"),
            "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json": load_fixture("companyfacts_aapl.json"),
        }
        for tag in ("EarningsPerShareDiluted", "NetIncomeLoss", "WeightedAverageNumberOfDilutedSharesOutstanding"):
            self.routes[edgar.CONCEPT_URL.format(cik="0000320193", tag=tag)] = load_fixture(f"concept_aapl_{tag}.json")
        self.docs = {}
        self.errors = {}
        self.requests = []

    def __call__(self, url, headers):
        from longview.data.edgar import EdgarError, NotFound
        self.requests.append((url, dict(headers)))
        if url in self.errors:
            raise EdgarError(self.errors[url])
        if url in self.routes:
            return json.loads(json.dumps(self.routes[url]))
        raise NotFound(url)

    def raw(self, url, headers, timeout=None):
        from longview.data.edgar import NotFound
        self.requests.append((url, dict(headers)))
        if url in self.docs:
            return self.docs[url]
        raise NotFound(url)


@pytest.fixture
def data_ws(ws, monkeypatch):
    """The tracker workspace plus an SEC contact, a fake price provider and the EDGAR fixture router."""
    cfg = yaml.safe_load((ws / "longview.yaml").read_text())
    cfg["data"] = {"price_provider": "fake", "sec_contact": "longview-tests contact@example.invalid"}
    (ws / "longview.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    monkeypatch.delenv("LONGVIEW_SEC_CONTACT", raising=False)
    from longview.data import edgar, prices
    router = EdgarRouter()
    monkeypatch.setattr(edgar, "http_get_json", router)
    monkeypatch.setattr(edgar, "http_get", router.raw)
    monkeypatch.setattr(edgar, "MIN_INTERVAL", 0)
    provider = FakeProvider.from_fixture()
    monkeypatch.setitem(prices.PROVIDERS, "fake", lambda: provider)
    return ws, provider, router


@pytest.fixture
def cli(data_ws, capsys):
    from longview.cli import main
    ws = data_ws[0]

    def _run(*args):
        code = main([args[0], "--workspace", str(ws), *args[1:]])
        cap = capsys.readouterr()
        return code, cap.out, cap.err
    return _run


def evidence(ws: Path):
    p = ws / "state" / "evidence.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []
