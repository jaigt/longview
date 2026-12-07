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
    "sleeves": {
        "core": {"name": "Core", "label": "core acct", "table": "distance", "cash_equivalents": ["MMF"],
                 "ceilings": {"Compounder": {"normal": 0.20, "hard": 0.25},
                              "Value": {"normal": 0.08, "hard": 0.10},
                              "default": {"normal": 0.05, "hard": 0.06}}},
        "side": {"name": "Side", "label": "side acct", "table": "deployment", "cash_equivalents": ["MMF"],
                 "bite": {"size": 1000, "name_cap": 4000, "cash_floor": 1000, "compounder_at_fair_tol": 0.02}},
    },
    "broker": {"core": {"account_contains": "A1", "exclude_asset_types": ["ETF"]},
               "side": {"account_contains": "B2"}},
    "broker_cash_asset_types": ["MUTUAL_FUND"],
}

LEVELS = """\
version: 1
proximity_band_pct: 10
move_flag_pct: 3
names:
  AAA:
    name: Alpha
    type: ENTRY
    bucket: Value
    sleeves: [core, side]
    fair: 100
    fair_label: "~$100"
    tiers:
      - {name: starter, level: 90, clock_reset: 2026-01-01}
  BBB:
    name: Beta
    type: ADD
    bucket: Compounder
    sleeves: [core]
    fair: 200
    fair_label: "~$200"
    tiers:
      - {name: starter, level: 190}
      - {name: fat pitch, level: 160}
  CCC:
    name: Gamma
    type: ENTRY
    bucket: Compounder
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
