"""Native positions input: a user-maintained holdings YAML.

    sleeves:
      core:
        - {symbol: AAA, shares: 10, cost_basis: 20.00}   # cost_basis is per share
        - {symbol: MMF, shares: 500}                     # a cash-equivalent symbol: real share count
        - {symbol: IDX1, shares: 40, role: core}         # optional role: core | active (see resolve_role)

Market value is shares x the quote's last price (falling back to prev_close, then cost basis;
cash-equivalents default to $1/share when no quote exists, e.g. a money-market fund). Returns {sleeve: {"invested", "cash", "total",
"names": {SYM: {qty, mv, avg, day_pnl, open_pnl, role}}}}. Only the sleeve's cash_equivalents are cash.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

import yaml

from .config import Config, ConfigError

ROLES = ("core", "active")


def resolve_role(cfg: Config, sym: str, explicit: object = None, asset_type: object = None) -> str:
    """explicit role on the position, else symbol in core_symbols, else asset type in core_asset_types, else active."""
    if explicit is not None:
        if explicit not in ROLES:
            raise ConfigError(f"position {sym}: role must be one of {', '.join(ROLES)}, got {explicit!r}")
        return str(explicit)
    if sym in cfg.core_symbols:
        return "core"
    if asset_type and str(asset_type).upper() in cfg.core_asset_types:
        return "core"
    return "active"


def load_holdings(path: Path, cfg: Config, quotes: Dict[str, dict], warnings: Optional[List[str]] = None) -> dict:
    """`warnings`, when given, collects a line for each holding that has no quote."""
    data = yaml.safe_load(Path(path).read_text()) or {}
    out: Dict[str, dict] = {}
    unquoted: set = set()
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
                if qty and not q.get("last") and warnings is not None and sym not in unquoted:
                    unquoted.add(sym)
                    warnings.append(f"{sym} (cash equivalent, sleeve {key}): no quote; valued at $1.00 a share")
                cash += qty * float(q.get("last") or 1.0)
                continue
            cost = float(e.get("cost_basis") or 0)
            last = q.get("last") or q.get("prev_close") or cost
            prev = q.get("prev_close")
            if qty and not (q.get("last") or prev) and warnings is not None:
                warnings.append(f"{sym} (sleeve {key}): no quote; valued at " + ("its cost basis" if cost else "$0 (no cost basis either)"))
            mv = qty * last
            names[sym] = {"qty": qty, "mv": mv, "avg": cost,
                          "day_pnl": qty * (q["last"] - prev) if q.get("last") and prev else None,
                          "open_pnl": mv - qty * cost if cost and (q.get("last") or prev) else None,
                          "role": resolve_role(cfg, sym, e.get("role"))}
            invested += mv
        out[key] = {"invested": invested, "cash": cash, "names": names, "total": invested + cash}
    return out
