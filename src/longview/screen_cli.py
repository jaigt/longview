"""CLI for idea screens: `screen divergence` (price change against trailing-EPS change over one span).

Exit codes: 0 ok (names EDGAR cannot value are listed as not computable) · 1 a fetch failed for at least
one symbol · 2 configuration or usage error (including no SEC contact).
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from .config import ConfigError, find_workspace, load_config


def add_commands(top, ws_help: str) -> None:
    sp = top.add_parser("screen", help="idea screens over the watchlist and bench")
    sp.add_argument("--workspace", help=ws_help)
    sp.add_argument("--refresh", action="store_true", help="ignore the EDGAR response cache")
    ss = sp.add_subparsers(dest="cmd", required=True)
    dv = ss.add_parser("divergence", help="price change vs trailing-EPS change over the same span, classified")
    dv.add_argument("symbols", nargs="*",
                    help="default: levels-file names, held active positions, watchlist headings and the bench roster")
    dv.add_argument("--years", type=int, default=1, help="span in years (default 1)")
    dv.add_argument("--date", help="window end YYYY-MM-DD (default today)")
    dv.add_argument("--json", action="store_true")
    sp.set_defaults(run=run_screen)


def run_screen(args) -> int:
    from . import screen as S
    from .data.edgar import EdgarClient
    from .data.prices import get_provider
    from .evidence import EvidenceLog, evidence_path
    from .store import Workspace
    if args.years < 1:
        raise ConfigError("--years must be 1 or more")
    try:
        end = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    except ValueError:
        raise ConfigError(f"--date must be YYYY-MM-DD, got {args.date!r}")
    root = Path(args.workspace).expanduser() if args.workspace else find_workspace(Path.cwd())
    cfg = load_config(root)
    syms = [s.upper() for s in args.symbols] or S.default_symbols(cfg, Workspace(cfg).load_levels())
    if not syms:
        raise ConfigError("no symbols: pass some, or add names to the levels file, watchlist or bench roster")
    client = EdgarClient.from_config(cfg, refresh=args.refresh)
    provider = get_provider(cfg.price_provider)
    assert cfg.state_dir is not None
    log = EvidenceLog(evidence_path(cfg.state_dir))
    try:
        res = S.divergence(client, provider, syms, args.years, end, log)
    finally:
        log.flush()
    sys.stdout.write(json.dumps(res, indent=1, default=str) + "\n" if args.json else S.render(res, provider.name))
    return S.exit_code(res)
