"""File-backed workspace state: levels file, state JSON, alerts log (append-only)."""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import List, Optional

import yaml

from .config import Config, ConfigError


class Workspace:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.root = cfg.root
        self.levels_path = cfg.levels_path
        self.prose_path = cfg.prose_path
        self.alerts_log = cfg.alerts_log
        self.state_path = cfg.state_path

    def load_levels(self) -> dict:
        with open(self.levels_path) as f:
            lv = yaml.safe_load(f)
        first = next(iter(self.cfg.sleeves))
        for sym, n in lv["names"].items():
            n.setdefault("tiers", [])
            n.setdefault("markers", [])
            n.setdefault("sleeves", [first])
            n.setdefault("status", "active")
            n.setdefault("no_add", [])
            for s in n["sleeves"]:
                if s not in self.cfg.sleeves:
                    raise ConfigError(f"{sym}: sleeve '{s}' is not defined in longview.yaml")
        return lv

    def load_state(self) -> dict:
        if self.state_path.exists():
            with open(self.state_path) as f:
                return json.load(f)
        return {"last_commit": None, "fx": {}, "runs": {}, "clocks": {}}

    def save_state(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        keys = sorted(state["runs"])[-40:]  # keep the last 40 snapshots
        state["runs"] = {k: state["runs"][k] for k in keys}
        with open(self.state_path, "w") as f:
            json.dump(state, f, indent=1, sort_keys=True)

    ALERT_RE = re.compile(r"^- (\d{4}-\d{2}-\d{2}) — ([A-Z./]+) \$?([\d,\.]+) reached ≤\s*\**(?:C?\$)?([\d,\.]+)")

    def parse_alerts(self) -> List[dict]:
        if not self.alerts_log.exists():
            return []
        out = []
        for line in self.alerts_log.read_text().splitlines():
            m = self.ALERT_RE.match(line.strip())
            if not m:
                continue
            d, sym, price, level = m.groups()
            out.append({"date": d, "symbol": sym.replace("/", "."), "price": float(price.replace(",", "")),
                        "level": float(level.replace(",", "")), "line": line.strip()})
        return out

    def alerts_since(self, since: Optional[str], today: dt.date, lookback_days: int = 7) -> List[dict]:
        """Entries dated on or after the baseline run date `since` (the watch writes after that day's
        brief, so a line dated `since` is unseen) and within `lookback_days` of `today`."""
        out = []
        for a in self.parse_alerts():
            d = a["date"]
            if since and d < since:
                continue
            if d > today.isoformat() or d < (today - dt.timedelta(days=lookback_days)).isoformat():
                continue
            out.append(a)
        return out

    def alert_exists(self, date: str, sym: str, level: float) -> bool:
        return any(a["date"] == date and a["symbol"] == sym and abs(a["level"] - level) < 1e-6
                   for a in self.parse_alerts())

    def append_alert(self, line: str) -> None:
        """Append one line; never rewrites existing content."""
        self.alerts_log.parent.mkdir(parents=True, exist_ok=True)
        needs_nl = False
        if self.alerts_log.exists() and self.alerts_log.stat().st_size:
            with open(self.alerts_log, "rb") as f:
                f.seek(-1, 2)
                needs_nl = f.read(1) != b"\n"
        with open(self.alerts_log, "a") as f:
            f.write(("\n" if needs_nl else "") + line + "\n")
