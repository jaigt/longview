"""`longview watch`: the after-close check as one model-free command.

    quotes   fetch the session's closes into state/quotes/quotes-SESSION.json (as `quotes fetch`)
    watch    the tracker's trip check on those closes, appending new trips to the alerts log

The watch is dated by the session, so a second run for the same session (or a weekend run that
sees Friday's closes again) finds its trips already logged and appends nothing. A symbol with no
close is a quotes failure: the watch still runs on the closes that did arrive, since a trip on those
is still true, and the command exits 1 naming the stage. Every run appends one line to
`<state_dir>/runs.jsonl` with `"job": "watch"`.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from . import tracker as T
from .config import ConfigError, find_workspace, load_config
from .evidence import EvidenceLog, evidence_path
from .store import Workspace

RUNS_LOG = "runs.jsonl"


def add_commands(top, ws_help: str) -> None:
    p = top.add_parser("watch", help="after-close check: fetch the session's closes, then the tracker's trip "
                       "check with new trips appended to the alerts log; no model")
    p.add_argument("--workspace", help=ws_help)
    p.add_argument("--date", help="latest session to consider, YYYY-MM-DD (default today)")
    p.add_argument("--dry-run", action="store_true", help="report trips without appending to the alerts log")
    p.set_defaults(run=run_watch)


def run_watch(args) -> int:
    from .cli import _positions, _quote_extras
    from .data import quotes as Q
    from .data.prices import get_provider
    root = Path(args.workspace).expanduser() if args.workspace else find_workspace(Path.cwd())
    cfg = load_config(root)
    assert cfg.state_dir is not None
    try:
        today = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    except ValueError:
        raise ConfigError(f"--date must be YYYY-MM-DD, got {args.date!r}")
    start = dt.datetime.now(dt.timezone.utc)
    ws = Workspace(cfg)
    stages = {"quotes": "not run", "watch": "not run"}
    failed = []
    session = None
    out = ""

    levels = ws.load_levels()
    log = EvidenceLog(evidence_path(cfg.state_dir))
    try:
        res = Q.fetch_quotes(cfg, levels, get_provider(cfg.price_provider), log, date=None, today=today)
        path = Q.write_quotes_file(cfg.state_dir, res)
        session = res["date"]
        if res["failures"]:
            failed.append("quotes")
            stages["quotes"] = "failed: no close for " + "; ".join(
                f"{s}: {why}" for s, why in sorted(res["failures"].items()))
        else:
            stages["quotes"] = (f"ok: {len(res['detail'])} closes for {session}"
                                + "".join(f"; warning: {w}" for w in res.get("warnings", [])))
    except Exception as e:  # provider missing, network down: reported by stage, never filled in
        res, path = None, None
        failed.append("quotes")
        stages["quotes"] = f"failed: {e or type(e).__name__}"
    finally:
        log.flush()

    if res is not None and res["quotes"]:
        try:
            quotes = T.load_quotes([str(path)], [])
            home, fx = _quote_extras([str(path)])
            state = ws.load_state()
            positions, pos_warnings = _positions(None, cfg, T.position_quotes(levels, quotes, home, fx, state))
            tres = T.compute(cfg, levels, quotes, home, fx, state, dt.date.fromisoformat(session),
                             positions, [])
            tres["warnings"] = pos_warnings + tres["warnings"]
            out = T.run_watch(ws, tres, not args.dry_run)
            trips = sum(1 for r in tres["rows"].values() if any(t["tripped"] for t in r["tiers"]))
            stages["watch"] = f"ok: {len(tres['rows'])} names, {trips} tripped"
        except Exception as e:
            failed.append("watch")
            stages["watch"] = f"failed: {e or type(e).__name__}"
    elif res is not None:
        stages["watch"] = "not run: no closes"

    code = 1 if failed else 0
    line = {"job": "watch", "date": today.isoformat(), "mode": "dry-run" if args.dry_run else "commit",
            "start": start.isoformat(timespec="seconds"),
            "end": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "session": session, "stages": {k: v[:300] for k, v in stages.items()}, "exit": code}
    runs = cfg.state_dir / RUNS_LOG
    runs.parent.mkdir(parents=True, exist_ok=True)
    with open(runs, "a") as f:
        f.write(json.dumps(line) + "\n")

    print(f"longview watch {session or today.isoformat()}{' (dry run)' if args.dry_run else ''}")
    for k, v in stages.items():
        print(f"  {k:<7} {v}")
    if out:
        print()
        sys.stdout.write(out)
    if failed:
        print(f"longview watch: FAILED at {', '.join(failed)}", file=sys.stderr)
    return code
