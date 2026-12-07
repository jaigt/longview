"""Workspace configuration: reads `longview.yaml` from the workspace root.

Schema (paths are relative to the workspace root)::

    version: 1
    paths:
      levels:     levels.yaml       # trip levels, fair values, bucket/type per name
      prose:      prose.md          # optional; companion text checked by `tracker check`
      state_dir:  state             # holds mos-state.json
      alerts_log: alerts-log.md     # append-only trip record
      holdings:   holdings.yaml     # optional default positions file (absent file = no positions)
    aliases:                        # levels-file symbol -> symbol used in the prose headings
      AAA: AAX
    buckets:                        # REQUIRED. Every name's `bucket:` must be one of these.
      Growth:
        ceilings: {normal: 0.20, hard: 0.25}   # position limits as a fraction of the sleeve total
        add_zone_vs_fair: 0.02      # optional: also an add candidate while spot <= fair * (1 + this)
        on_trip: "text shown with a watch alert for this bucket"   # optional
    sleeves:                        # REQUIRED, ordered, any number; key = id used by names in the levels file
      core:
        label: "Core account"       # display text (default: the key)
        cash_equivalents: [MMF]     # symbols counted as cash; everything else is part of the allocation
        broker_accounts: ["Acct 1"] # exact account identifiers in a broker file (adapter only)
        ceilings:                   # optional per-bucket override of the bucket's ceilings
          Growth: {normal: 0.10, hard: 0.15}
        add_size: 5000              # optional: enables the "adds available" line and add math
        cash_floor: 5000            # optional, needs add_size: warn when cash after an add falls below it
        name_cap: 20000             # optional, needs add_size: warn when an add would exceed it in one name
    data:                           # optional; used by `quotes`, `edgar` and `valuation`
      price_provider: yfinance      # default yfinance (needs the `yfinance` extra)
      sec_contact: "Name email@example.com"  # SEC fair-access User-Agent; LONGVIEW_SEC_CONTACT overrides it

The sleeve's total is its non-cash positions plus its cash; weights and headroom are against that total.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import yaml

CONFIG_NAME = "longview.yaml"
STATE_FILE = "mos-state.json"


class ConfigError(Exception):
    pass


@dataclass
class Bucket:
    name: str
    normal: float
    hard: float
    add_zone_vs_fair: Optional[float] = None
    on_trip: str = ""


@dataclass
class Sleeve:
    key: str
    label: str
    cash_equivalents: List[str] = field(default_factory=list)
    broker_accounts: List[str] = field(default_factory=list)
    ceilings: Dict[str, Dict[str, float]] = field(default_factory=dict)
    add_size: Optional[float] = None
    cash_floor: Optional[float] = None
    name_cap: Optional[float] = None


@dataclass
class Config:
    root: Path
    levels_path: Path
    prose_path: Optional[Path]
    state_path: Path
    alerts_log: Path
    holdings_path: Optional[Path]
    aliases: Dict[str, str]
    buckets: Dict[str, Bucket]
    sleeves: Dict[str, Sleeve]
    state_dir: Optional[Path] = None
    price_provider: str = "yfinance"
    sec_contact: Optional[str] = None


def find_workspace(start: Path) -> Path:
    start = start.resolve()
    for p in [start, *start.parents]:
        if (p / CONFIG_NAME).exists():
            return p
    raise ConfigError(f"no {CONFIG_NAME} found in {start} or any parent; pass --workspace")


def _opt_float(d: dict, k: str) -> Optional[float]:
    return float(d[k]) if d.get(k) is not None else None


def load_config(root: Path) -> Config:
    root = Path(root).expanduser().resolve()
    path = root / CONFIG_NAME
    if not path.exists():
        raise ConfigError(f"{path} not found")
    raw = yaml.safe_load(path.read_text()) or {}
    paths = raw.get("paths", {}) or {}

    def p(key: str, default: Optional[str]) -> Optional[Path]:
        v = paths.get(key, default)
        return (root / v) if v else None

    buckets: Dict[str, Bucket] = {}
    for name, b in (raw.get("buckets") or {}).items():
        c = (b or {}).get("ceilings")
        if not c:
            raise ConfigError(f"bucket {name}: ceilings {{normal, hard}} are required")
        buckets[str(name)] = Bucket(str(name), float(c["normal"]), float(c["hard"]),
                                    _opt_float(b, "add_zone_vs_fair"), b.get("on_trip") or "")
    if not buckets:
        raise ConfigError(f"{CONFIG_NAME}: at least one bucket is required under `buckets:`")

    sleeves: Dict[str, Sleeve] = {}
    account_owner: Dict[str, str] = {}
    for key, s in (raw.get("sleeves") or {}).items():
        s = s or {}
        key = str(key)
        accounts = [str(a) for a in s.get("broker_accounts", [])]
        for a in accounts:
            if a in account_owner and account_owner[a] != key:
                raise ConfigError(f"broker account '{a}' is mapped to two sleeves: {account_owner[a]} and {key}")
            account_owner[a] = key
        ceilings = {}
        for b, c in (s.get("ceilings") or {}).items():
            if b not in buckets:
                raise ConfigError(f"sleeve {key}: ceilings override names unknown bucket '{b}'")
            ceilings[b] = {"normal": float(c["normal"]), "hard": float(c["hard"])}
        sl = Sleeve(key=key, label=str(s.get("label", key)),
                    cash_equivalents=[str(c).upper() for c in s.get("cash_equivalents", [])],
                    broker_accounts=accounts, ceilings=ceilings, add_size=_opt_float(s, "add_size"),
                    cash_floor=_opt_float(s, "cash_floor"), name_cap=_opt_float(s, "name_cap"))
        if sl.add_size is None and (sl.cash_floor is not None or sl.name_cap is not None):
            raise ConfigError(f"sleeve {key}: cash_floor and name_cap need add_size")
        sleeves[key] = sl
    if not sleeves:
        raise ConfigError(f"{CONFIG_NAME}: at least one sleeve is required under `sleeves:`")
    state_dir = p("state_dir", "state")
    levels = p("levels", "levels.yaml")
    alerts = p("alerts_log", "alerts-log.md")
    assert state_dir is not None and levels is not None and alerts is not None
    data = raw.get("data") or {}
    contact = data.get("sec_contact")
    return Config(root=root, levels_path=levels, prose_path=p("prose", None),
                  state_path=state_dir / STATE_FILE, alerts_log=alerts,
                  holdings_path=p("holdings", "holdings.yaml"),
                  aliases={str(k): str(v) for k, v in (raw.get("aliases") or {}).items()},
                  buckets=buckets, sleeves=sleeves, state_dir=state_dir,
                  price_provider=str(data.get("price_provider") or "yfinance"),
                  sec_contact=str(contact).strip() if contact else None)
