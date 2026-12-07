"""`longview` console entry point. Currently one command group: `longview tracker`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import tracker as T
from .config import ConfigError, find_workspace, load_config
from .store import Workspace


def _positions(path: Optional[str], cfg, quotes: dict):
    """Return (positions, warnings)."""
    if not path:
        if cfg.holdings_path and cfg.holdings_path.exists():
            path = str(cfg.holdings_path)
        else:
            return {}, []
    if path.lower().endswith(".json"):
        from .adapters.broker_json import load_broker_json  # optional adapter, imported lazily
        return load_broker_json(path, cfg)
    from .holdings import load_holdings
    return load_holdings(Path(path), cfg, quotes), []


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="longview")
    top = ap.add_subparsers(dest="group", required=True)
    tp = top.add_parser("tracker", help="margin-of-safety tracker")
    tp.add_argument("--workspace", help="workspace root containing longview.yaml (default: search upward from cwd)")
    sub = tp.add_subparsers(dest="cmd", required=True)

    sub.add_parser("symbols", help="print the symbols to quote")
    sub.add_parser("check", help="diff the levels file against the prose file")

    def common(p):
        p.add_argument("--quotes", action="append", default=[], help="quotes JSON file (repeatable)")
        p.add_argument("--quote", action="append", default=[], help="override SYM=price (repeatable)")
        p.add_argument("--home", action="append", default=[], help="home-market close SYM=price, e.g. ABC.TO=2827.94")
        p.add_argument("--fx", action="append", default=[], help="FX rate PAIR=rate, e.g. USDCAD=1.3917")
        p.add_argument("--positions", help="holdings YAML, or a broker positions .json (adapter)")
        p.add_argument("--date", help="run date YYYY-MM-DD (default today)")
        p.add_argument("--json", help="also write the full result as JSON to this path")

    pr = sub.add_parser("render", help="working-record tables as markdown")
    common(pr)
    pr.add_argument("--commit", action="store_true", help="persist state (one caller per day should do this)")
    pw = sub.add_parser("watch", help="after-close trip check")
    common(pw)
    pw.add_argument("--append-alerts", action="store_true", help="append new trips to the alerts log")
    pc = sub.add_parser("clock", help="show or set a trip clock (manual correction / seeding)")
    pc.add_argument("key", nargs="?", help='clock key "SYM|tier name"')
    pc.add_argument("--set", type=int, help="set the count")
    pc.add_argument("--since", help="count_since date YYYY-MM-DD")
    pc.add_argument("--dates", help="comma-separated run dates already counted")
    return ap


def run_tracker(args) -> int:
    root = Path(args.workspace).expanduser() if args.workspace else find_workspace(Path.cwd())
    cfg = load_config(root)
    ws = Workspace(cfg)
    levels = ws.load_levels()

    if args.cmd == "clock":
        state = ws.load_state()
        if args.key and args.set is not None:
            clk = state["clocks"].get(args.key, {"count": 0, "count_since": None, "dates": []})
            clk["count"] = args.set
            if args.since:
                clk["count_since"] = args.since
            if args.dates:
                clk["dates"] = [d for d in args.dates.split(",") if d]
            state["clocks"][args.key] = clk
            ws.save_state(state)
        for k, v in sorted(state["clocks"].items()):
            if not args.key or k == args.key:
                print(f"{k}: trip {v['count']}/3 since {v.get('count_since')} · counted {v.get('dates')}")
        return 0

    if args.cmd == "symbols":
        syms = [s for s, n in levels["names"].items() if n.get("status", "active") == "active"]
        print("symbols to quote: " + ", ".join(syms))
        for s, n in levels["names"].items():
            if n.get("spot_from"):
                f = n["spot_from"]
                print(f"also needed: {f['home']} close and {f['fx']} rate → pass as --home {f['home']}=<close> --fx {f['fx']}=<rate>")
        return 0

    if args.cmd == "check":
        problems = T.check_config(ws, levels)
        if problems:
            print(f"{ws.levels_path.name} vs {ws.prose_path.name if ws.prose_path else 'prose'} — DIVERGENCE:")
            for p in problems:
                print(f"- {p}")
            return 1
        print(f"{ws.levels_path.name} and {ws.prose_path.name if ws.prose_path else 'prose'} agree on every level, fair label and status.")
        return 0

    quotes = T.load_quotes(args.quotes, args.quote)
    home, fx = T.kv_list(args.home), T.kv_list(args.fx)
    today = T.parse_date(args.date)
    state = ws.load_state()
    positions, pos_warnings = _positions(args.positions, cfg, quotes)
    prior = [d for d in state.get("runs", {}) if d < today.isoformat()]
    alerts = ws.alerts_since(max(prior) if prior else None, today) if args.cmd == "render" else []
    res = T.compute(cfg, levels, quotes, home, fx, state, today, positions, alerts)
    res["warnings"] = pos_warnings + res["warnings"]
    if args.cmd == "render":
        res["warnings"] = T.check_config(ws, levels) + res["warnings"]

    if args.json:
        with open(args.json, "w") as f:
            json.dump(res, f, indent=1, default=str)

    if args.cmd == "render":
        sys.stdout.write(T.render_markdown(res, cfg))
        if args.commit:
            T.commit_state(ws, state, res)
            sys.stdout.write(f"\n<!-- state committed for {res['date']} → {ws.state_path.relative_to(ws.root)} -->\n")
        return 0
    sys.stdout.write(T.run_watch(ws, res, args.append_alerts))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run_tracker(args)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
