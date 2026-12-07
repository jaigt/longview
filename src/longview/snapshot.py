"""Daily snapshot: one structured JSON file per day, and the deterministic diff between two of them.

A snapshot is built from the tracker's `compute()` result for a date plus the portfolio view. By
default that result is the day's saved tracker output (`<state_dir>/tracker/tracker-DATE.json`,
written by `longview daily`), so the snapshot, the charts and the brief's tables cannot disagree.
Writing one never touches tracker state (clocks, runs, alerts); re-running a date overwrites that
day's file. Files live at `<state_dir>/snapshots/YYYY-MM-DD.json`.

Snapshot schema (version 1)::

    {"schema": 1, "date", "baseline": last committed run date | null,
     "thresholds": {"proximity_band": 0.10, "move_flag": 0.03},
     "fx": {...}, "warnings": [...],
     "names": {SYM: {"symbol", "name", "type", "bucket", "spot", "spot_src", "fair", "vs_fair",
                     "day_pct", "d_spot", "flags": [...], "held": bool, "shares": float | null,
                     "nearest": {"name", "level", "dist"} | null,
                     "tiers": [{"name", "level", "dist", "tripped", "resolved"}]}},
     "holdings": {SYM: {"shares", "mv", "role", "sleeves": {sleeve: shares}}},   # non-cash positions
     "sleeves": {key: label},
     "portfolios": {NAME: {"sleeves": [...], "total", "active_share", "core_share", "cash_share",
                           "active_target", "over_target", "concentration_level",
                           "active": {SYM: {"mv", "pct_of_portfolio", "concentrated",
                                            "sleeves": {key: {"weight", "ceiling_normal", "ceiling_hard",
                                                              "over_normal", "over_hard"}}}},
                           "core": {SYM: {"mv", "pct_of_portfolio"}}}}}
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional

from .config import Config, ConfigError

SCHEMA = 1
MIX_THRESHOLD = 0.01  # a change in the active/core/cash share of a portfolio is reported beyond one point
SHARE_EPS = 1e-9


def snapshot_dir(cfg: Config) -> Path:
    assert cfg.state_dir is not None
    return cfg.state_dir / "snapshots"


def snapshot_path(cfg: Config, date: str) -> Path:
    return snapshot_dir(cfg) / f"{date}.json"


def list_dates(cfg: Config) -> List[str]:
    d = snapshot_dir(cfg)
    if not d.exists():
        return []
    out = []
    for p in d.glob("*.json"):
        try:
            dt.date.fromisoformat(p.stem)
        except ValueError:
            continue
        out.append(p.stem)
    return sorted(out)


def load(cfg: Config, date: str) -> dict:
    p = snapshot_path(cfg, date)
    if not p.exists():
        raise ConfigError(f"no snapshot for {date} ({p}); run `longview snapshot --date {date}` first")
    return json.loads(p.read_text())


def build(cfg: Config, levels: dict, res: dict, positions: dict) -> dict:
    held: Dict[str, dict] = {}
    for key, pos in positions.items():
        for sym, h in pos["names"].items():
            e = held.setdefault(sym, {"shares": 0.0, "mv": 0.0, "role": h.get("role", "active"), "sleeves": {}})
            e["shares"] += h["qty"]
            e["mv"] += h["mv"]
            e["sleeves"][key] = e["sleeves"].get(key, 0.0) + h["qty"]

    names = {}
    for sym, r in sorted(res["rows"].items()):
        n = r["nearest"]
        names[sym] = {
            "symbol": sym, "name": r["name"], "type": r["type"], "bucket": r["bucket"],
            "spot": r["spot"], "spot_src": r["spot_src"], "fair": r["fair"], "vs_fair": r["vs_fair"],
            "day_pct": r["day_pct"], "d_spot": r["d_spot"], "flags": list(r["flags"]),
            "held": sym in held, "shares": held[sym]["shares"] if sym in held else None,
            "nearest": {"name": n["name"], "level": n["level"], "dist": n["dist"]} if n else None,
            "tiers": [{"name": t["name"], "level": t["level"], "dist": t["dist"],
                       "tripped": bool(t["tripped"] or t["logged_trip"]), "resolved": bool(t.get("resolved"))}
                      for t in sorted(r["tiers"], key=lambda t: -t["level"])],
        }

    portfolios = {}
    for pname, pf in sorted(res["portfolios"].items()):
        active = {}
        for sym, e in pf["active_positions"].items():
            sl = {}
            for key in e["sleeves"]:
                w = res["sizing"].get(key, {}).get("weights", {}).get(sym)
                if w is None or w["weight"] is None:
                    continue
                sl[key] = {"weight": w["weight"], "ceiling_normal": w["ceiling_normal"],
                           "ceiling_hard": w["ceiling_hard"],
                           "over_normal": w["weight"] > w["ceiling_normal"], "over_hard": bool(w["over_hard"])}
            active[sym] = {"mv": e["mv"], "pct_of_portfolio": e["pct_of_portfolio"],
                           "concentrated": bool(e["concentrated"]), "sleeves": sl}
        portfolios[pname] = {
            "sleeves": list(pf["sleeves"]), "total": pf["total"], "active_share": pf["active_share"],
            "core_share": pf["core_share"], "cash_share": pf["cash_share"],
            "active_target": pf["active_target"], "over_target": bool(pf["over_target"]),
            "concentration_level": pf["concentration_level"], "active": active,
            "core": {s: {"mv": e["mv"], "pct_of_portfolio": e["pct_of_portfolio"]}
                     for s, e in pf["core_positions"].items()}}

    return {"schema": SCHEMA, "date": res["date"], "baseline": res["last_commit"],
            "thresholds": {"proximity_band": levels.get("proximity_band_pct", 10) / 100,
                           "move_flag": levels.get("move_flag_pct", 3) / 100},
            "fx": res["fx"], "warnings": res["warnings"], "names": names,
            "holdings": {s: held[s] for s in sorted(held)},
            "sleeves": {k: sl.label for k, sl in cfg.sleeves.items()}, "portfolios": portfolios}


def from_tracker_output(cfg: Config, levels: dict, date: str) -> dict:
    """Build the snapshot from the day's saved tracker result (it carries the positions it used)."""
    from .validate import tracker_dir
    p = tracker_dir(cfg) / f"tracker-{date}.json"
    if not p.exists():
        raise ConfigError(f"no saved tracker output for {date} ({p}); run `longview daily --date {date}`, "
                          "or pass --quotes to compute one here")
    res = json.loads(p.read_text())
    if "positions" not in res:
        raise ConfigError(f"{p} predates saved positions; re-run `longview daily --date {date}`, or pass --quotes")
    return build(cfg, levels, res, res["positions"])


def write(cfg: Config, snap: dict) -> Path:
    p = snapshot_path(cfg, snap["date"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(snap, indent=1, sort_keys=True, default=str) + "\n")
    return p


# ----------------------------------------------------------------------------- diff
CATEGORIES = ("trips", "band", "moves", "holdings", "flags", "mix", "tracking")


def _spot_change(a: dict, b: dict) -> Optional[float]:
    if not a.get("spot") or a["spot_src"].split(" @")[0] != b["spot_src"].split(" @")[0]:
        return None
    return b["spot"] / a["spot"] - 1


def diff(a: dict, b: dict) -> dict:
    """What changed from snapshot `a` (earlier) to `b`. Category order is fixed (CATEGORIES); inside a
    category entries are sorted by symbol (moves: largest first), so equal inputs give equal output."""
    out: Dict[str, list] = {c: [] for c in CATEGORIES}
    an, bn = a["names"], b["names"]

    for sym in sorted(set(an) | set(bn)):
        if sym not in bn:
            out["tracking"].append({"symbol": sym, "change": "no longer tracked"})
        elif sym not in an:
            out["tracking"].append({"symbol": sym, "change": "newly tracked"})

    for sym in sorted(set(an) & set(bn)):
        x, y = an[sym], bn[sym]
        ox = {t["name"]: t for t in x["tiers"]}
        for t in y["tiers"]:
            was = ox.get(t["name"], {}).get("tripped", False)
            if t["tripped"] != was:
                out["trips"].append({"symbol": sym, "tier": t["name"], "level": t["level"],
                                     "change": "tripped" if t["tripped"] else "un-tripped", "spot": y["spot"]})
        was_near, is_near = "near" in x["flags"], "near" in y["flags"]
        if is_near and not was_near:
            out["band"].append({"symbol": sym, "change": "entered", "dist": (y["nearest"] or {}).get("dist")})
        elif was_near and not is_near and "TRIPPED" not in y["flags"]:  # leaving by tripping is under `trips`
            out["band"].append({"symbol": sym, "change": "left", "dist": (y["nearest"] or {}).get("dist")})

    thr = b["thresholds"]["move_flag"]
    moves = []
    for sym in sorted(set(an) & set(bn)):
        since = _spot_change(an[sym], bn[sym])
        day = bn[sym].get("day_pct")
        if (since is not None and abs(since) >= thr) or (day is not None and abs(day) >= thr):
            moves.append({"symbol": sym, "since_snapshot_pct": since, "day_pct": day, "spot": bn[sym]["spot"]})
    moves.sort(key=lambda m: (-max(abs(m["since_snapshot_pct"] or 0), abs(m["day_pct"] or 0)), m["symbol"]))
    out["moves"] = moves

    ah, bh = a["holdings"], b["holdings"]
    for sym in sorted(set(ah) | set(bh)):
        if sym not in ah:
            out["holdings"].append({"symbol": sym, "change": "new", "shares": bh[sym]["shares"]})
        elif sym not in bh:
            out["holdings"].append({"symbol": sym, "change": "closed", "shares_before": ah[sym]["shares"]})
        elif abs(ah[sym]["shares"] - bh[sym]["shares"]) > SHARE_EPS:
            out["holdings"].append({"symbol": sym, "change": "shares", "shares_before": ah[sym]["shares"],
                                    "shares": bh[sym]["shares"]})

    def flagmap(s: dict) -> Dict[tuple, bool]:
        m: Dict[tuple, bool] = {}
        for pn, pf in s["portfolios"].items():
            m[(pn, "", "over_target")] = pf["over_target"]
            for sym, e in pf["active"].items():
                m[(pn, sym, "concentrated")] = e["concentrated"]
                for key, w in e["sleeves"].items():
                    m[(pn, sym, f"over_normal_ceiling:{key}")] = w["over_normal"]
                    m[(pn, sym, f"over_hard_ceiling:{key}")] = w["over_hard"]
        return m
    fa, fb = flagmap(a), flagmap(b)
    for k in sorted(set(fa) | set(fb)):
        was, now = fa.get(k, False), fb.get(k, False)
        if was != now:
            out["flags"].append({"portfolio": k[0], "symbol": k[1] or None, "flag": k[2],
                                 "change": "on" if now else "off"})

    for pn in sorted(set(a["portfolios"]) & set(b["portfolios"])):
        for kind in ("active", "core", "cash"):
            x, y = a["portfolios"][pn][kind + "_share"], b["portfolios"][pn][kind + "_share"]
            if x is not None and y is not None and abs(y - x) > MIX_THRESHOLD + 1e-12:
                out["mix"].append({"portfolio": pn, "kind": kind, "before": x, "after": y, "change": y - x})
    return {"date": b["date"], "against": a["date"], "categories": out,
            "empty": not any(out.values())}


def _pct(x: Optional[float], sign: bool = True) -> str:
    return "n/a" if x is None else (f"{x*100:+.1f}%" if sign else f"{x*100:.1f}%")


def _num(x: float) -> str:
    return f"{x:,.4f}".rstrip("0").rstrip(".")


def render_diff(d: dict) -> str:
    c = d["categories"]
    out = [f"Snapshot diff {d['against']} → {d['date']}"]
    if d["empty"]:
        out.append("No changes.")
        return "\n".join(out) + "\n"

    def section(title: str, lines: List[str]) -> None:
        if lines:
            out.append("")
            out.append(title)
            out.extend(f"- {ln}" for ln in lines)
    section("Trips", [f"{e['symbol']} {e['tier']} (≤ ${e['level']:,.2f}) {e['change']} at ${e['spot']:,.2f}" for e in c["trips"]])
    section("Proximity band", [f"{e['symbol']} {e['change']} the band ({_pct(e['dist'])} from nearest tier)" for e in c["band"]])
    section("Moves", [f"{e['symbol']} ${e['spot']:,.2f}: {_pct(e['since_snapshot_pct'])} since {d['against']}, day {_pct(e['day_pct'])}" for e in c["moves"]])
    hl = []
    for e in c["holdings"]:
        if e["change"] == "new":
            hl.append(f"{e['symbol']} new position, {_num(e['shares'])} sh")
        elif e["change"] == "closed":
            hl.append(f"{e['symbol']} closed (was {_num(e['shares_before'])} sh)")
        else:
            hl.append(f"{e['symbol']} {_num(e['shares_before'])} → {_num(e['shares'])} sh")
    section("Holdings", hl)
    section("Flags", [f"{e['portfolio']}{' ' + e['symbol'] if e['symbol'] else ''}: {e['flag'].replace('_', ' ')} turned {e['change']}" for e in c["flags"]])
    section("Mix", [f"{e['portfolio']} {e['kind']} {_pct(e['before'], False)} → {_pct(e['after'], False)} ({e['change']*100:+.1f} pts)" for e in c["mix"]])
    section("Tracking", [f"{e['symbol']} {e['change']}" for e in c["tracking"]])
    return "\n".join(out) + "\n"


def previous_date(cfg: Config, date: str) -> Optional[str]:
    earlier = [d for d in list_dates(cfg) if d < date]
    return earlier[-1] if earlier else None
