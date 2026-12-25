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
        portfolio: personal         # optional: one owner's money. Sleeves without it share portfolio "default"
    core_symbols: [IDX1]            # optional: positions of these symbols have role `core` (not actively sized)
    core_asset_types: [ETF, FUND]   # optional: broker-file positions with one of these `asset_type` values are `core`
    portfolios:                     # optional settings per portfolio name used by a sleeve (or "default")
      personal:
        concentration_level: 0.10   # flag an active position at or above this share of the portfolio (default 0.10)
        active_target: 0.60         # optional: flag when active positions exceed this share of the portfolio
    data:                           # optional; used by `quotes`, `edgar` and `valuation`
      price_provider: yfinance      # default yfinance (needs the `yfinance` extra)
      sec_contact: "Name email@example.com"  # SEC fair-access User-Agent; LONGVIEW_SEC_CONTACT overrides it
      predecessor_cik: {SYM: 12345}  # optional: the CIK (no leading zeros) holding a symbol's filings from before a
                                     # successor registrant (new CIK, same ticker) took over; `edgar` and
                                     # `valuation` read both
      market_context: {SPY: "S&P 500 ETF"}   # optional: what `daily` records for the backdrop ({} turns it off;
                                             # absent = longview.data.market.DEFAULT)

Every position has a role. Resolution order: `role: core|active` on the position in the holdings file;
else its symbol is in `core_symbols`; else (broker file only) its `asset_type` is in `core_asset_types`;
else `active`. A sleeve's ceiling base is its active positions plus its cash; weights, headroom, ceiling
flags and add math use that base, and core positions get no ceilings. A portfolio's total is active + core +
cash across all of its sleeves; each active position is also shown as a share of that total (summed across
sleeves when held in several). Thresholds must be between 0 and 1.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import yaml

CONFIG_NAME = "longview.yaml"
STATE_FILE = "mos-state.json"
DEFAULT_PORTFOLIO = "default"
PORTFOLIO_KEYS = ("concentration_level", "active_target")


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
    portfolio: str = DEFAULT_PORTFOLIO


@dataclass
class Portfolio:
    name: str
    concentration_level: float = 0.10
    active_target: Optional[float] = None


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
    core_symbols: List[str] = field(default_factory=list)
    core_asset_types: List[str] = field(default_factory=list)
    portfolios: Dict[str, Portfolio] = field(default_factory=dict)
    state_dir: Optional[Path] = None
    price_provider: str = "yfinance"
    sec_contact: Optional[str] = None
    market_context: Optional[Dict[str, str]] = None   # None = the built-in default set
    predecessor_cik: Dict[str, str] = field(default_factory=dict)   # symbol -> 10-digit CIK


def find_workspace(start: Path) -> Path:
    start = start.resolve()
    for p in [start, *start.parents]:
        if (p / CONFIG_NAME).exists():
            return p
    raise ConfigError(f"no {CONFIG_NAME} found in {start} or any parent; pass --workspace")


def _opt_float(d: dict, k: str) -> Optional[float]:
    return float(d[k]) if d.get(k) is not None else None


def _str_list(raw: dict, key: str, norm) -> List[str]:
    v = raw.get(key)
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ConfigError(f"{CONFIG_NAME}: {key} must be a list of strings")
    return [norm(x) for x in v]


def _threshold(where: str, key: str, v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
        raise ConfigError(f"{where}: {key} must be a number between 0 and 1, got {v!r}")
    return float(v)


def _load_portfolios(raw, used: set) -> Dict[str, Portfolio]:
    if raw is not None and not isinstance(raw, dict):
        raise ConfigError(f"{CONFIG_NAME}: portfolios must be a mapping of portfolio name to settings")
    out: Dict[str, Portfolio] = {}
    for name, d in (raw or {}).items():
        name, d = str(name), d or {}
        if name not in used:
            raise ConfigError(f"portfolios: '{name}' is not the portfolio of any sleeve (sleeves use: {', '.join(sorted(used))})")
        if not isinstance(d, dict):
            raise ConfigError(f"portfolio {name}: settings must be a mapping")
        unknown = sorted(set(d) - set(PORTFOLIO_KEYS))
        if unknown:
            raise ConfigError(f"portfolio {name}: unknown key(s) {', '.join(map(str, unknown))}; allowed: {', '.join(PORTFOLIO_KEYS)}")
        pf = Portfolio(name)
        if d.get("concentration_level") is not None:
            pf.concentration_level = _threshold(f"portfolio {name}", "concentration_level", d["concentration_level"])
        if d.get("active_target") is not None:
            pf.active_target = _threshold(f"portfolio {name}", "active_target", d["active_target"])
        out[name] = pf
    return out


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
                    cash_floor=_opt_float(s, "cash_floor"), name_cap=_opt_float(s, "name_cap"),
                    portfolio=str(s.get("portfolio") or DEFAULT_PORTFOLIO))
        if sl.add_size is None and (sl.cash_floor is not None or sl.name_cap is not None):
            raise ConfigError(f"sleeve {key}: cash_floor and name_cap need add_size")
        sleeves[key] = sl
    if not sleeves:
        raise ConfigError(f"{CONFIG_NAME}: at least one sleeve is required under `sleeves:`")
    core_symbols = _str_list(raw, "core_symbols", lambda x: x.upper().replace("/", "."))
    core_asset_types = _str_list(raw, "core_asset_types", str.upper)
    portfolios = _load_portfolios(raw.get("portfolios"), {sl.portfolio for sl in sleeves.values()})
    state_dir = p("state_dir", "state")
    levels = p("levels", "levels.yaml")
    alerts = p("alerts_log", "alerts-log.md")
    assert state_dir is not None and levels is not None and alerts is not None
    data = raw.get("data") or {}
    contact = data.get("sec_contact")
    market = data.get("market_context")
    if market is not None:
        if isinstance(market, list) and all(isinstance(x, str) for x in market):
            market = {x: x for x in market}
        if not isinstance(market, dict):
            raise ConfigError(f"{CONFIG_NAME}: data.market_context must be a mapping of symbol to label (or a list of symbols)")
        market = {str(k).upper(): str(v) for k, v in market.items()}
    pred = data.get("predecessor_cik") or {}
    if not isinstance(pred, dict) or not all(str(v).strip().isdigit() for v in pred.values()):
        raise ConfigError(f"{CONFIG_NAME}: data.predecessor_cik must map a symbol to a numeric CIK")
    return Config(root=root, levels_path=levels, prose_path=p("prose", None),
                  state_path=state_dir / STATE_FILE, alerts_log=alerts,
                  holdings_path=p("holdings", "holdings.yaml"),
                  aliases={str(k): str(v) for k, v in (raw.get("aliases") or {}).items()},
                  buckets=buckets, sleeves=sleeves, core_symbols=core_symbols,
                  core_asset_types=core_asset_types, portfolios=portfolios,
                  state_dir=state_dir,
                  price_provider=str(data.get("price_provider") or "yfinance"),
                  sec_contact=str(contact).strip() if contact else None, market_context=market,
                  predecessor_cik={str(k).upper(): str(v).strip().zfill(10) for k, v in pred.items()})


# ----------------------------------------------------------------------------- notes and briefs (validate, journal)
BRIEF_BUDGET_DEFAULTS = {"read_words_quiet": 700, "read_words_signal": 1400, "total_words": 2500}


@dataclass
class NotesConfig:
    """Where research notes, journal entries and briefs live, and the brief's word budgets.

    Read from longview.yaml::

        paths:
          research: research        # research notes (default: research)
          journal:  journal         # decision journal entries + index.md (default: journal)
          journal_index: index.md   # the decision log's file name in that folder (default: index.md)
          briefs:   briefs          # daily briefs (default: briefs)
        brief:
          read_words_quiet: 700     # the read (above the rule) on a quiet day
          read_words_signal: 1400   # the read on a signal day
          total_words: 2500         # the whole file
          ignore_terms: ["Fund 100"]  # extra names whose digits are not data (added to the built-in list)
    """
    research_dir: Path
    journal_dir: Path
    journal_index: str
    briefs_dir: Path
    read_words_quiet: int = 700
    read_words_signal: int = 1400
    total_words: int = 2500
    ignore_terms: List[str] = field(default_factory=list)


def load_notes_config(cfg: Config) -> NotesConfig:
    raw = yaml.safe_load((cfg.root / CONFIG_NAME).read_text()) or {}
    paths = raw.get("paths") or {}
    brief = raw.get("brief") or {}
    if not isinstance(brief, dict):
        raise ConfigError(f"{CONFIG_NAME}: brief must be a mapping")
    unknown = sorted(set(brief) - set(BRIEF_BUDGET_DEFAULTS) - {"ignore_terms"})
    if unknown:
        raise ConfigError(f"{CONFIG_NAME}: brief: unknown key(s) {', '.join(map(str, unknown))}")
    budgets = {}
    for k, default in BRIEF_BUDGET_DEFAULTS.items():
        v = brief.get(k, default)
        if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
            raise ConfigError(f"{CONFIG_NAME}: brief.{k} must be a positive whole number of words, got {v!r}")
        budgets[k] = v
    terms = brief.get("ignore_terms") or []
    if not isinstance(terms, list) or not all(isinstance(t, str) and t.strip() for t in terms):
        raise ConfigError(f"{CONFIG_NAME}: brief.ignore_terms must be a list of non-empty strings")
    return NotesConfig(research_dir=cfg.root / str(paths.get("research") or "research"),
                       journal_dir=cfg.root / str(paths.get("journal") or "journal"),
                       journal_index=str(paths.get("journal_index") or "index.md"),
                       briefs_dir=cfg.root / str(paths.get("briefs") or "briefs"),
                       ignore_terms=list(terms), **budgets)
