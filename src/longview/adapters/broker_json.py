"""Optional input adapter: a broker's positions export.

Reads {"accounts": [{"account": <label>, "positions": [{symbol, asset_type, quantity, market_value,
average_price, day_pnl, open_pnl}]}]}. Each sleeve claims an account whose label contains the
sleeve's `broker.account_contains`; `broker.exclude_asset_types` drops ballast from the sleeve and
cash comes from the sleeve's cash_equivalents plus the top-level `broker_cash_asset_types`.
Nothing in the core imports this module except the CLI's --positions *.json path.
"""
from __future__ import annotations

import json
from typing import Dict

from ..config import Config


def load_broker_json(path: str, cfg: Config) -> dict:
    with open(path) as f:
        data = json.load(f)
    out: Dict[str, dict] = {}
    for acct in data.get("accounts", []):
        label = acct.get("account", "")
        sleeve = next((s for s in cfg.sleeves.values()
                       if s.broker.get("account_contains") and s.broker["account_contains"] in label), None)
        if sleeve is None:
            continue
        exclude = set(sleeve.broker.get("exclude_asset_types", []))
        names, value, cash = {}, 0.0, 0.0
        for p in acct.get("positions", []):
            sym = str(p["symbol"]).upper().replace("/", ".")
            mv = float(p.get("market_value") or 0)
            if p.get("asset_type") in cfg.broker_cash_asset_types or sym in sleeve.cash_equivalents:
                cash += mv
                continue
            if p.get("asset_type") in exclude:
                continue
            names[sym] = {"qty": float(p.get("quantity") or 0), "mv": mv,
                          "avg": float(p.get("average_price") or 0), "day_pnl": p.get("day_pnl"),
                          "open_pnl": p.get("open_pnl")}
            value += mv
        out[sleeve.key] = {"sleeve_value": value, "cash": cash, "names": names, "total": value + cash}
    return out
