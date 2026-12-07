"""Workspace configuration: reads `longview.yaml` from the workspace root.

Schema (every key optional unless marked; paths are relative to the workspace root)::

    version: 1
    paths:
      levels:    context/mos-levels.yaml      # trip levels, fair values, tags (canonical for numbers)
      prose:     context/mos-watch-config.md  # prose companion checked by `tracker check`; null to skip
      state_dir: Briefs/.state                # holds mos-state.json
      alerts_log: Research/alerts-log.md      # append-only trip record
      holdings:  holdings.yaml                # default native positions file; null/absent file = no positions
    aliases:                                  # levels-file symbol -> symbol used in the prose file's headings
      LINEA: LINEB
    sleeves:                                  # REQUIRED, ordered, any number; key = id used in the levels file
      core:
        name: Core                  # display name (default: key)
        label: "acct 1"             # shown in table headings (default: key)
        table: distance             # distance (trip table + markers + sizing) | deployment (bite table)
        cash_equivalents: [MMF]     # symbols counted as cash, not as positions
        cash_label: MMF             # name shown for cash in the deployment summary (default: first cash symbol)
        ceilings:                   # position-size limits as a fraction of the sleeve's non-cash value
          Compounder: {normal: 0.20, hard: 0.25}
          Value:      {normal: 0.08, hard: 0.10}
          default:    {normal: 0.08, hard: 0.10}   # used for any other bucket
      side:
        table: deployment
        bite:                       # fixed-size add math (mutually exclusive with ceilings)
          size: 10000               # smallest whole-share purchase >= this many dollars
          name_cap: 40000           # max dollars in one name after the add
          cash_floor: 10000         # cash after an add below this is "last bite before new cash"
          compounder_at_fair_tol: 0.02
    broker:                         # only read by the optional broker-JSON adapter
      core: {account_contains: "xyz", exclude_asset_types: [COLLECTIVE_INVESTMENT]}
    broker_cash_asset_types: [MUTUAL_FUND]

`ceilings` and `bite` are the two sizing styles; a sleeve may have one or neither.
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
class Sleeve:
    key: str
    name: str
    label: str
    table: str = "distance"
    cash_equivalents: List[str] = field(default_factory=list)
    cash_label: str = "cash"
    ceilings: Optional[Dict[str, Dict[str, float]]] = None
    bite: Optional[Dict[str, float]] = None
    broker: Dict = field(default_factory=dict)


@dataclass
class Config:
    root: Path
    levels_path: Path
    prose_path: Optional[Path]
    state_path: Path
    alerts_log: Path
    holdings_path: Optional[Path]
    aliases: Dict[str, str]
    sleeves: Dict[str, Sleeve]
    broker_cash_asset_types: List[str]


def find_workspace(start: Path) -> Path:
    start = start.resolve()
    for p in [start, *start.parents]:
        if (p / CONFIG_NAME).exists():
            return p
    raise ConfigError(f"no {CONFIG_NAME} found in {start} or any parent; pass --workspace")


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

    sleeves: Dict[str, Sleeve] = {}
    for key, s in (raw.get("sleeves") or {}).items():
        s = s or {}
        table = s.get("table", "distance")
        if table not in ("distance", "deployment"):
            raise ConfigError(f"sleeve {key}: table must be 'distance' or 'deployment'")
        if s.get("ceilings") and s.get("bite"):
            raise ConfigError(f"sleeve {key}: ceilings and bite are mutually exclusive")
        cash = [str(c).upper() for c in s.get("cash_equivalents", [])]
        bite = s.get("bite")
        if bite:
            bite = {"size": float(bite["size"]), "name_cap": float(bite["name_cap"]),
                    "cash_floor": float(bite.get("cash_floor", bite["size"])),
                    "compounder_at_fair_tol": float(bite.get("compounder_at_fair_tol", 0.02))}
        ceilings = s.get("ceilings")
        if ceilings:
            ceilings = {b: {"normal": float(c["normal"]), "hard": float(c["hard"])} for b, c in ceilings.items()}
        sleeves[str(key)] = Sleeve(
            key=str(key), name=s.get("name", str(key)), label=s.get("label", str(key)), table=table,
            cash_equivalents=cash, cash_label=s.get("cash_label") or (cash[0] if cash else "cash"),
            ceilings=ceilings or None, bite=bite or None,
            broker=(raw.get("broker") or {}).get(key, {}) or {})
    if not sleeves:
        raise ConfigError(f"{CONFIG_NAME}: at least one sleeve is required under `sleeves:`")
    state_dir = p("state_dir", "state")
    return Config(
        root=root, levels_path=p("levels", "levels.yaml"), prose_path=p("prose", None),
        state_path=state_dir / STATE_FILE, alerts_log=p("alerts_log", "alerts-log.md"),
        holdings_path=p("holdings", "holdings.yaml"),
        aliases={str(k): str(v) for k, v in (raw.get("aliases") or {}).items()},
        sleeves=sleeves, broker_cash_asset_types=list(raw.get("broker_cash_asset_types", [])))
