"""Native positions input: a user-maintained holdings YAML.

    sleeves:
      core:
        - {symbol: AAA, shares: 10, cost_basis: 20.00}   # cost_basis is per share
        - {symbol: MMF, shares: 500}                     # a cash-equivalent symbol: shares = dollars

Market value is shares x the quote's last price (falling back to prev_close, then cost basis;
cash-equivalents default to $1/share). Returns {sleeve: {"invested", "cash", "total",
"names": {SYM: {qty, mv, avg, day_pnl, open_pnl}}}}. Only the sleeve's cash_equivalents are cash.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict

import yaml

from .config import Config


def load_holdings(path: Path, cfg: Config, quotes: Dict[str, dict]) -> dict:
    data = yaml.safe_load(Path(path).read_text()) or {}
    out: Dict[str, dict] = {}
    for key, entries in (data.get("sleeves") or {}).items():
        sl = cfg.sleeves.get(key)
        if sl is None:
            continue
        names, invested, cash = {}, 0.0, 0.0
        for e in entries or []:
            sym = str(e["symbol"]).upper().replace("/", ".")
            qty = float(e.get("shares", 0))
            q = quotes.get(sym, {})
            if sym in sl.cash_equivalents:
                cash += qty * float(q.get("last") or 1.0)
                continue
            cost = float(e.get("cost_basis") or 0)
            last = q.get("last") or q.get("prev_close") or cost
            prev = q.get("prev_close")
            mv = qty * last
            names[sym] = {"qty": qty, "mv": mv, "avg": cost,
                          "day_pnl": qty * (q["last"] - prev) if q.get("last") and prev else None,
                          "open_pnl": mv - qty * cost if cost else None}
            invested += mv
        out[key] = {"invested": invested, "cash": cash, "names": names, "total": invested + cash}
    return out
