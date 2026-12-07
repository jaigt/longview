"""Optional input adapter: a broker's positions export.

Reads {"accounts": [{"account": <identifier>, "positions": [{symbol, quantity, market_value,
average_price, day_pnl, open_pnl, asset_type}]}]}; `asset_type` is optional and feeds the role
rule (config `core_asset_types`). A sleeve claims accounts listed in its `broker_accounts`
(exact identifier match). Several accounts may feed one sleeve and are merged; accounts that map to
no sleeve are returned in the warnings and otherwise ignored. Only the sleeve's cash_equivalents
are cash. Nothing in the core imports this module except the CLI's --positions *.json path.
"""
from __future__ import annotations

import json
from typing import Dict, List, Optional, Tuple

from ..config import Config
from ..holdings import resolve_role


def _add(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None and b is None:
        return None
    return (a or 0.0) + (b or 0.0)


def load_broker_json(path: str, cfg: Config) -> Tuple[dict, List[str]]:
    with open(path) as f:
        data = json.load(f)
    owner = {a: s.key for s in cfg.sleeves.values() for a in s.broker_accounts}
    out: Dict[str, dict] = {}
    unmapped: List[str] = []
    for acct in data.get("accounts", []):
        label = acct.get("account", "")
        key = owner.get(label)
        if key is None:
            unmapped.append(label)
            continue
        sl = cfg.sleeves[key]
        o = out.setdefault(key, {"invested": 0.0, "cash": 0.0, "names": {}, "total": 0.0})
        for p in acct.get("positions", []):
            sym = str(p["symbol"]).upper().replace("/", ".")
            mv = float(p.get("market_value") or 0)
            if sym in sl.cash_equivalents:
                o["cash"] += mv
                continue
            qty, avg = float(p.get("quantity") or 0), float(p.get("average_price") or 0)
            cur = o["names"].get(sym)
            if cur is None:
                o["names"][sym] = {"qty": qty, "mv": mv, "avg": avg, "day_pnl": p.get("day_pnl"),
                                   "open_pnl": p.get("open_pnl"),
                                   "role": resolve_role(cfg, sym, None, p.get("asset_type"))}
            else:  # same symbol in two accounts of one sleeve: merge, share-weighted average cost
                tq = cur["qty"] + qty
                cur["avg"] = (cur["avg"] * cur["qty"] + avg * qty) / tq if tq else 0.0
                cur["qty"], cur["mv"] = tq, cur["mv"] + mv
                cur["day_pnl"] = _add(cur["day_pnl"], p.get("day_pnl"))
                cur["open_pnl"] = _add(cur["open_pnl"], p.get("open_pnl"))
            o["invested"] += mv
        o["total"] = o["invested"] + o["cash"]
    warnings = []
    if unmapped:
        warnings.append("broker accounts not mapped to any sleeve (ignored): " + ", ".join(unmapped))
    return out, warnings
